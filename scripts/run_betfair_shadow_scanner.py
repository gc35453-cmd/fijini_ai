"""Betfair Realtime Shadow Scanner v0 (Fase 6e).

Captura ticks de Betfair Exchange en modo SHADOW, **delayed key only**, sin
recomendar apuestas reales. Aplica guardrails de Fase 6c y nunca activa
``is_confirmable``: la key es DELAYED y este scanner no es infraestructura
de trading.

SEGURIDAD (invariants no negociables):

- NUNCA llama placeOrders/cancelOrders/replaceOrders/updateOrders.
- NUNCA escribe en paper_bets / shadow_bets / bankroll_ledger /
  prematch_value_signals / picks. Sólo escribe en tablas ``opportunity_*``.
- ``is_confirmable`` siempre ``0`` con app_key_type='delayed'. Una constraint
  de DB lo enforza, además del check de código.
- Default mode ``CAPTURE_ONLY``: no crea oportunidades; sólo persiste ticks.
- ``SHADOW_WITH_STATIC_REFERENCE`` puede crear oportunidades pero todas con
  ``is_confirmable=0`` y ``reason_not_confirmable='delayed_key'`` o
  ``stale_reference_or_delayed_key``.
- Sólo escribe reportes en ``docs/audit_artifacts/``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import sqlite3
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:
    from dotenv import load_dotenv as _load_dotenv

    _load_dotenv(ROOT / ".env")
except Exception:
    pass

ALLOWED_OUT_DIR = Path("docs/audit_artifacts")

# Hard invariants
APP_KEY_TYPE = "delayed"
SCANNER_SOURCE = "betfair_direct"
SOCCER_EVENT_TYPE_ID = "1"
MIN_LOOP_INTERVAL_SEC = 30

FORBIDDEN_METHODS = ("place_orders", "cancel_orders", "replace_orders", "update_orders")
PROTECTED_EXISTING_TABLES = (
    "paper_bets",
    "shadow_bets",
    "bankroll_ledger",
    "prematch_value_signals",
    "odds_snapshots",
    "fixtures_results",
    "fixture_statistics",
    "agent_predictions_log",
    "pipeline_runs",
)

LEAGUE_NAME_EXACT = {
    "german bundesliga": 78,
    "english premier league": 39,
    "spanish la liga": 140,
    "italian serie a": 135,
    "dutch eredivisie": 88,
    "french ligue 1": 61,
    "brazilian serie a": 71,
    "portuguese primeira liga": 94,
    # 'turkish super lig': 203 — DELIBERATELY EXCLUDED (not on Betfair)
}
EXCLUDED_LEAGUE_IDS = {203}

MARKET_TYPE_TO_ID = {"MATCH_ODDS": 1, "OVER_UNDER_25": 5}
MARKET_ID_TO_KEY = {1: "match_1x2", 5: "ou_2_5"}
M5_LINE = 2.5

logger = logging.getLogger("betfair_shadow_scanner")


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------


SHADOW_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS opportunity_scanner_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at_utc TEXT NOT NULL,
    ended_at_utc TEXT,
    mode TEXT NOT NULL,
    source TEXT NOT NULL,
    app_key_type TEXT NOT NULL,
    loop_interval_sec INTEGER NOT NULL,
    status TEXT NOT NULL,
    summary_json TEXT
);

CREATE TABLE IF NOT EXISTS opportunity_ticks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL,
    captured_at_utc TEXT NOT NULL,
    fixture_id INTEGER,
    betfair_event_id INTEGER,
    betfair_market_id TEXT,
    market_id INTEGER,
    market_key TEXT,
    line REAL,
    selection_key TEXT,
    back_price REAL,
    back_size REAL,
    lay_price REAL,
    lay_size REAL,
    market_status TEXT,
    runner_status TEXT,
    total_matched_market REAL,
    raw_hash TEXT,
    raw_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_opp_ticks_run ON opportunity_ticks(run_id);
CREATE INDEX IF NOT EXISTS idx_opp_ticks_market ON opportunity_ticks(betfair_market_id, captured_at_utc);

CREATE TABLE IF NOT EXISTS opportunity_candidates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL,
    first_seen_at_utc TEXT NOT NULL,
    last_seen_at_utc TEXT NOT NULL,
    expires_at_utc TEXT,
    status TEXT NOT NULL,
    fixture_id INTEGER,
    betfair_event_id INTEGER,
    betfair_market_id TEXT,
    market_id INTEGER NOT NULL,
    market_key TEXT NOT NULL,
    line REAL,
    selection_key TEXT NOT NULL,
    reference_source TEXT,
    reference_prob REAL,
    fair_odds REAL,
    offered_odds REAL NOT NULL,
    offered_size REAL,
    edge REAL,
    commission_assumption REAL,
    min_edge REAL,
    min_size REAL,
    min_odds REAL,
    max_odds REAL,
    app_key_type TEXT NOT NULL,
    is_confirmable INTEGER NOT NULL DEFAULT 0,
    reason_not_confirmable TEXT,
    segment_key TEXT,
    metadata_json TEXT,
    CHECK (is_confirmable IN (0, 1)),
    CHECK (app_key_type <> 'delayed' OR is_confirmable = 0)
);
CREATE INDEX IF NOT EXISTS idx_opp_cand_run ON opportunity_candidates(run_id);
CREATE INDEX IF NOT EXISTS idx_opp_cand_status ON opportunity_candidates(status);

CREATE TABLE IF NOT EXISTS opportunity_candidate_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    candidate_id INTEGER NOT NULL,
    event_at_utc TEXT NOT NULL,
    event_type TEXT NOT NULL,
    previous_status TEXT,
    new_status TEXT,
    details_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_opp_cand_evt ON opportunity_candidate_events(candidate_id, event_at_utc);

CREATE TABLE IF NOT EXISTS opportunity_settlements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    candidate_id INTEGER NOT NULL,
    settled_at_utc TEXT NOT NULL,
    result_status TEXT,
    outcome TEXT,
    simulated_stake_units REAL,
    simulated_pnl_units REAL,
    simulated_roi REAL,
    close_price REAL,
    close_edge REAL,
    clv REAL,
    settlement_details_json TEXT
);
"""


def ensure_schema(conn: sqlite3.Connection) -> list[str]:
    """Create opportunity_* tables if missing. Returns list of tables created/present."""
    conn.executescript(SHADOW_SCHEMA_SQL)
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'opportunity_%'"
    ).fetchall()
    return [r[0] for r in rows]


# ---------------------------------------------------------------------------
# Config + helpers
# ---------------------------------------------------------------------------


@dataclass
class ScannerConfig:
    mode: str = "CAPTURE_ONLY"
    duration_sec: int = 120
    loop_interval_sec: int = 30
    hours_ahead: int = 48
    min_edge: float = 0.06
    max_edge: float = 0.10
    min_odds: float = 1.40
    max_odds: float = 6.00
    min_back_size: float = 100.0
    min_minutes_to_kickoff: int = 30
    commission_assumption: float = 0.05

    def __post_init__(self) -> None:
        if self.mode not in {"CAPTURE_ONLY", "SHADOW_WITH_STATIC_REFERENCE"}:
            raise ValueError(f"unsupported mode {self.mode}")
        if self.loop_interval_sec < MIN_LOOP_INTERVAL_SEC:
            raise ValueError(
                f"loop_interval_sec must be >= {MIN_LOOP_INTERVAL_SEC} (got {self.loop_interval_sec})"
            )


def _utcnow_str() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _segment_key(market_id: int, league_id: int | None, edge: float | None) -> str:
    edge_bucket = "na"
    if edge is not None:
        if edge < 0.06:
            edge_bucket = "lt_06"
        elif edge < 0.10:
            edge_bucket = "06_10"
        else:
            edge_bucket = "ge_10"
    return f"M{market_id}|L{league_id}|{edge_bucket}"


def _runner_hash(row: dict[str, Any]) -> str:
    blob = json.dumps(
        {
            "m": row["betfair_market_id"],
            "s": row["selection_key"],
            "l": row.get("line"),
            "bp": row.get("back_price"),
            "bs": row.get("back_size"),
            "lp": row.get("lay_price"),
            "ls": row.get("lay_size"),
            "ms": row.get("market_status"),
            "rs": row.get("runner_status"),
        },
        sort_keys=True,
    )
    return hashlib.sha1(blob.encode("utf-8")).hexdigest()[:16]


# ---------------------------------------------------------------------------
# Guardrails
# ---------------------------------------------------------------------------


def guardrail_eligible(
    *,
    market_status: str | None,
    runner_status: str | None,
    back_size: float | None,
    offered_odds: float | None,
    edge: float | None,
    minutes_to_kickoff: float | None,
    league_id: int | None,
    cfg: ScannerConfig,
) -> tuple[bool, str | None]:
    """Return (eligible, skip_reason)."""
    if league_id in EXCLUDED_LEAGUE_IDS:
        return False, "league_excluded"
    if market_status != "OPEN":
        return False, "market_not_open"
    if runner_status != "ACTIVE":
        return False, "runner_not_active"
    if back_size is None or back_size < cfg.min_back_size:
        return False, "back_size_below_min"
    if offered_odds is None or offered_odds < cfg.min_odds:
        return False, "odds_below_min"
    if offered_odds > cfg.max_odds:
        return False, "odds_above_max"
    if edge is None:
        return False, "edge_unavailable"
    if edge < cfg.min_edge:
        return False, "edge_below_min"
    if edge > cfg.max_edge:
        return False, "edge_above_max"
    if minutes_to_kickoff is None or minutes_to_kickoff < cfg.min_minutes_to_kickoff:
        return False, "kickoff_too_close"
    return True, None


# ---------------------------------------------------------------------------
# Static reference (optional mode)
# ---------------------------------------------------------------------------


def _power_devig(probs: dict[str, float]) -> dict[str, float] | None:
    try:
        from backend.devig import power_devig

        if not probs or any(p <= 0 for p in probs.values()):
            return None
        out = power_devig(probs)
        if abs(sum(out.values()) - 1.0) > 1e-6:
            return None
        return out
    except Exception:
        return None


def fetch_static_reference(
    conn: sqlite3.Connection,
    fixture_id: int,
    market_id: int,
    line: float | None,
) -> tuple[dict[str, float] | None, str | None, float | None]:
    """Build reference fair probs from latest Pinnacle snapshot in odds_snapshots.

    Returns (fair_probs_or_None, source_label, age_hours_of_oldest_selection).
    Source is always tagged 'pinnacle_api_football_static' and the caller must
    treat it as STALE.
    """
    if market_id == 1:
        selections = ("home", "draw", "away")
        line_filter = "line IS NULL"
        line_args: tuple = ()
    elif market_id == 5:
        if line is None or abs(line - M5_LINE) > 1e-9:
            return None, None, None
        selections = ("over", "under")
        line_filter = "line = ?"
        line_args = (M5_LINE,)
    else:
        return None, None, None

    raw: dict[str, float] = {}
    ages: list[float] = []
    now = datetime.now(timezone.utc)
    for sel in selections:
        row = conn.execute(
            f"""
            SELECT odds, captured_at_utc FROM odds_snapshots
             WHERE fixture_id=? AND market_id=? AND selection_key=?
               AND source='api_football' AND bookmaker_id=4
               AND {line_filter}
             ORDER BY captured_at_utc DESC LIMIT 1
            """,
            (fixture_id, market_id, sel, *line_args),
        ).fetchone()
        if not row or row[0] is None or row[0] <= 1.0:
            return None, None, None
        raw[sel] = 1.0 / float(row[0])
        try:
            ts = datetime.fromisoformat(str(row[1]).replace("Z", "+00:00"))
            ages.append((now - ts).total_seconds() / 3600.0)
        except Exception:
            ages.append(9999.0)

    fair = _power_devig(raw)
    if fair is None:
        return None, None, None
    oldest_age = max(ages)
    return fair, "pinnacle_api_football_static", oldest_age


# ---------------------------------------------------------------------------
# Fixture matching
# ---------------------------------------------------------------------------


def _normalize_team(name: str) -> str:
    n = name.strip().lower()
    for suffix in (" fc", " sc", " cf", " ac", " afc"):
        if n.endswith(suffix):
            n = n[: -len(suffix)].rstrip()
    return " ".join(n.split())


def match_fixture(
    conn: sqlite3.Connection,
    home: str | None,
    away: str | None,
    league_id: int | None,
    kickoff_utc: str | None,
) -> int | None:
    if not home or not away or league_id is None:
        return None
    h = _normalize_team(home)
    a = _normalize_team(away)
    rows = conn.execute(
        """
        SELECT fixture_id, home_team, away_team FROM fixtures_results
         WHERE league_id=?
           AND UPPER(COALESCE(status,'')) NOT IN ('FT','AET','PEN')
        """,
        (league_id,),
    ).fetchall()
    for fid, fh, fa in rows:
        if fh and fa:
            nh = _normalize_team(str(fh))
            na = _normalize_team(str(fa))
            if (h == nh and a == na) or ((h in nh or nh in h) and (a in na or na in a)):
                return int(fid)
    return None


# ---------------------------------------------------------------------------
# Betfair fetchers (read-only)
# ---------------------------------------------------------------------------


def _get_client():
    import betfairlightweight  # type: ignore

    app_key = os.getenv("BETFAIR_APP_KEY", "").strip()
    username = os.getenv("BETFAIR_USERNAME", "").strip()
    password = os.getenv("BETFAIR_PASSWORD", "").strip()
    cert_path = os.getenv("BETFAIR_CERT_PATH", "").strip()
    key_path = os.getenv("BETFAIR_KEY_PATH", "").strip()

    if not (app_key and username and password):
        raise RuntimeError("BETFAIR_APP_KEY/USERNAME/PASSWORD not configured")

    cert_dir = os.path.dirname(cert_path) if cert_path else None
    has_certs = bool(
        cert_dir and os.path.isfile(cert_path) and os.path.isfile(key_path)
    )
    client = betfairlightweight.APIClient(
        username=username,
        password=password,
        app_key=app_key,
        certs=cert_dir if has_certs else None,
    )
    if has_certs:
        client.login()
    else:
        client.login_interactive()
    return client


def _discover_mapping(client) -> dict[int, int]:
    from betfairlightweight import filters as bf_filters  # type: ignore

    comps = client.betting.list_competitions(
        filter=bf_filters.market_filter(event_type_ids=[SOCCER_EVENT_TYPE_ID])
    )
    mapping: dict[int, int] = {}
    for c in comps:
        name = (c.competition.name or "").strip().lower()
        lid = LEAGUE_NAME_EXACT.get(name)
        if lid is not None and lid not in EXCLUDED_LEAGUE_IDS:
            mapping[int(c.competition.id)] = lid
    return mapping


def _fetch_catalogue(client, comp_ids: list[int], hours_ahead: int) -> list[Any]:
    from betfairlightweight import filters as bf_filters  # type: ignore

    now = datetime.now(timezone.utc)
    end = now + timedelta(hours=hours_ahead)
    time_range = {
        "from": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "to": end.strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    out: list[Any] = []
    for cid in comp_ids:
        try:
            batch = client.betting.list_market_catalogue(
                filter=bf_filters.market_filter(
                    event_type_ids=[SOCCER_EVENT_TYPE_ID],
                    market_type_codes=list(MARKET_TYPE_TO_ID.keys()),
                    competition_ids=[str(cid)],
                    market_start_time=time_range,
                ),
                market_projection=[
                    "RUNNER_DESCRIPTION",
                    "EVENT",
                    "COMPETITION",
                    "MARKET_START_TIME",
                    "MARKET_DESCRIPTION",
                ],
                max_results=100,
                sort="FIRST_TO_START",
            )
            out.extend(batch)
        except Exception as exc:
            logger.warning(
                "catalogue fetch failed comp=%s: %s", cid, type(exc).__name__
            )
    return out


def _fetch_books(client, market_ids: list[str]) -> list[Any]:
    from betfairlightweight import filters as bf_filters  # type: ignore

    BATCH = 40
    books: list[Any] = []
    for i in range(0, len(market_ids), BATCH):
        batch = market_ids[i : i + BATCH]
        try:
            res = client.betting.list_market_book(
                market_ids=batch,
                price_projection=bf_filters.price_projection(
                    price_data=["EX_BEST_OFFERS"]
                ),
            )
            books.extend(res)
        except Exception as exc:
            logger.warning("book fetch failed: %s", type(exc).__name__)
    return books


# ---------------------------------------------------------------------------
# Scanner
# ---------------------------------------------------------------------------


@dataclass
class ScannerStats:
    loops_completed: int = 0
    ticks_captured: int = 0
    candidates_created: int = 0
    confirmable_candidates: int = 0  # MUST stay 0
    unique_events: set = field(default_factory=set)
    unique_markets: set = field(default_factory=set)
    unique_runners: set = field(default_factory=set)
    markets_by_type: dict[str, int] = field(default_factory=dict)
    runners_with_back_price: int = 0
    runners_with_back_size: int = 0
    runners_with_lay_price: int = 0
    runners_with_lay_size: int = 0
    liquid_runners_n: int = 0
    liquid_markets_n: int = 0
    skipped: dict[str, int] = field(default_factory=dict)
    loop_latencies_ms: list[float] = field(default_factory=list)
    errors: list[dict[str, Any]] = field(default_factory=list)


class ShadowScanner:
    def __init__(self, conn: sqlite3.Connection, cfg: ScannerConfig, client=None):
        self.conn = conn
        self.cfg = cfg
        self.client = client
        self.stats = ScannerStats()
        # Hard guard: never invoke forbidden methods on the client
        if client is not None:
            for name in FORBIDDEN_METHODS:
                # Wrap method to raise if invoked
                if hasattr(getattr(client, "betting", object()), name):
                    self._patch_forbidden(client, name)

    @staticmethod
    def _patch_forbidden(client, name: str) -> None:
        def _refuse(*args, **kwargs):
            raise RuntimeError(
                f"SHADOW SCANNER REFUSED to call forbidden method {name}"
            )

        try:
            setattr(client.betting, name, _refuse)
        except Exception:
            pass

    def create_run(self) -> int:
        cur = self.conn.execute(
            """
            INSERT INTO opportunity_scanner_runs
              (started_at_utc, mode, source, app_key_type, loop_interval_sec, status)
            VALUES (?, ?, ?, ?, ?, 'RUNNING')
            """,
            (
                _utcnow_str(),
                self.cfg.mode,
                SCANNER_SOURCE,
                APP_KEY_TYPE,
                self.cfg.loop_interval_sec,
            ),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def finalize_run(self, run_id: int, status: str, summary: dict[str, Any]) -> None:
        self.conn.execute(
            """
            UPDATE opportunity_scanner_runs
               SET ended_at_utc=?, status=?, summary_json=?
             WHERE id=?
            """,
            (_utcnow_str(), status, json.dumps(summary), run_id),
        )
        self.conn.commit()

    def _persist_tick(self, run_id: int, row: dict[str, Any]) -> None:
        row["raw_hash"] = _runner_hash(row)
        self.conn.execute(
            """
            INSERT INTO opportunity_ticks
              (run_id, captured_at_utc, fixture_id, betfair_event_id, betfair_market_id,
               market_id, market_key, line, selection_key, back_price, back_size,
               lay_price, lay_size, market_status, runner_status, total_matched_market,
               raw_hash, raw_json)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                run_id,
                row["captured_at_utc"],
                row.get("fixture_id"),
                row.get("betfair_event_id"),
                row["betfair_market_id"],
                row.get("market_id"),
                row.get("market_key"),
                row.get("line"),
                row["selection_key"],
                row.get("back_price"),
                row.get("back_size"),
                row.get("lay_price"),
                row.get("lay_size"),
                row.get("market_status"),
                row.get("runner_status"),
                row.get("total_matched_market"),
                row["raw_hash"],
                None,  # raw_json trimmed; ticks already contain all fields
            ),
        )

    def _persist_candidate(
        self,
        run_id: int,
        tick: dict[str, Any],
        edge: float,
        fair_prob: float,
        fair_odds: float,
        reference_source: str,
        reason_not_confirmable: str,
        kickoff_utc: str | None,
    ) -> int:
        # Hard invariant: never confirmable with delayed key
        is_confirmable = 0
        if APP_KEY_TYPE != "delayed":  # defensive — never true in v0
            is_confirmable = 0
        segment = _segment_key(tick["market_id"], tick.get("league_id"), edge)
        meta = {
            "kickoff_utc": kickoff_utc,
            "home_team": tick.get("home_team"),
            "away_team": tick.get("away_team"),
            "competition_id": tick.get("competition_id"),
            "league_id": tick.get("league_id"),
        }
        cur = self.conn.execute(
            """
            INSERT INTO opportunity_candidates
              (run_id, first_seen_at_utc, last_seen_at_utc, expires_at_utc, status,
               fixture_id, betfair_event_id, betfair_market_id, market_id, market_key,
               line, selection_key, reference_source, reference_prob, fair_odds,
               offered_odds, offered_size, edge, commission_assumption, min_edge,
               min_size, min_odds, max_odds, app_key_type, is_confirmable,
               reason_not_confirmable, segment_key, metadata_json)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                run_id,
                tick["captured_at_utc"],
                tick["captured_at_utc"],
                kickoff_utc,
                "SHADOW_DETECTED",
                tick.get("fixture_id"),
                tick.get("betfair_event_id"),
                tick["betfair_market_id"],
                tick["market_id"],
                tick["market_key"],
                tick.get("line"),
                tick["selection_key"],
                reference_source,
                fair_prob,
                fair_odds,
                tick["back_price"],
                tick["back_size"],
                edge,
                self.cfg.commission_assumption,
                self.cfg.min_edge,
                self.cfg.min_back_size,
                self.cfg.min_odds,
                self.cfg.max_odds,
                APP_KEY_TYPE,
                is_confirmable,
                reason_not_confirmable,
                segment,
                json.dumps(meta),
            ),
        )
        cand_id = int(cur.lastrowid)
        self.conn.execute(
            """
            INSERT INTO opportunity_candidate_events
              (candidate_id, event_at_utc, event_type, previous_status, new_status, details_json)
            VALUES (?,?,?,?,?,?)
            """,
            (
                cand_id,
                tick["captured_at_utc"],
                "DETECTED",
                None,
                "SHADOW_DETECTED",
                json.dumps({"edge": edge, "offered_odds": tick["back_price"]}),
            ),
        )
        return cand_id

    def _bump_skip(self, reason: str | None) -> None:
        if reason:
            self.stats.skipped[reason] = self.stats.skipped.get(reason, 0) + 1

    def _process_runner(
        self,
        run_id: int,
        cat: Any,
        book: Any,
        runner_meta: dict[int, dict[str, Any]],
        mapping: dict[int, int],
    ) -> None:
        market_type = cat.description.market_type if cat.description else None
        if not market_type or market_type not in MARKET_TYPE_TO_ID:
            return
        our_market_id = MARKET_TYPE_TO_ID[market_type]
        market_key = MARKET_ID_TO_KEY[our_market_id]
        line: float | None = None
        if market_type == "OVER_UNDER_25":
            line = M5_LINE

        event_id = int(cat.event.id) if cat.event else None
        event_name = cat.event.name if cat.event else ""
        comp_id = int(cat.competition.id) if cat.competition else None
        comp_name = cat.competition.name if cat.competition else None
        league_id = mapping.get(comp_id) if comp_id else None
        if league_id in EXCLUDED_LEAGUE_IDS:
            self._bump_skip("league_excluded")
            return
        kickoff = (
            cat.market_start_time.isoformat().replace("+00:00", "Z")
            if cat.market_start_time
            else None
        )
        kickoff_dt: datetime | None = None
        if cat.market_start_time:
            try:
                ko = cat.market_start_time
                if ko.tzinfo is None:
                    ko = ko.replace(tzinfo=timezone.utc)
                kickoff_dt = ko
            except Exception:
                kickoff_dt = None
        minutes_to_kickoff: float | None = None
        if kickoff_dt is not None:
            minutes_to_kickoff = (
                kickoff_dt - datetime.now(timezone.utc)
            ).total_seconds() / 60.0

        home_team: str | None = None
        away_team: str | None = None
        if " v " in event_name:
            parts = event_name.split(" v ", 1)
            home_team, away_team = parts[0].strip(), parts[1].strip()
        fixture_id = match_fixture(self.conn, home_team, away_team, league_id, kickoff)

        market_status = getattr(book, "status", None)
        total_matched = getattr(book, "total_matched", None)
        captured_at = _utcnow_str()

        self.stats.unique_events.add(event_id)
        self.stats.unique_markets.add(cat.market_id)
        self.stats.markets_by_type[market_type] = (
            self.stats.markets_by_type.get(market_type, 0) + 1
        )

        for runner in getattr(book, "runners", []) or []:
            runner_status = getattr(runner, "status", None)
            sid = getattr(runner, "selection_id", None)
            self.stats.unique_runners.add((cat.market_id, sid))
            name = (runner_meta.get(sid, {}) or {}).get("name", "")
            ex = getattr(runner, "ex", None)
            atb = getattr(ex, "available_to_back", None) or [] if ex else []
            atl = getattr(ex, "available_to_lay", None) or [] if ex else []
            back_price = atb[0].price if atb else None
            back_size = atb[0].size if atb else None
            lay_price = atl[0].price if atl else None
            lay_size = atl[0].size if atl else None
            if back_price is not None and back_price > 0:
                self.stats.runners_with_back_price += 1
            if back_size is not None and back_size > 0:
                self.stats.runners_with_back_size += 1
            if lay_price is not None and lay_price > 0:
                self.stats.runners_with_lay_price += 1
            if lay_size is not None and lay_size > 0:
                self.stats.runners_with_lay_size += 1

            sel_key = self._normalize_selection(
                market_type, name, our_market_id, home_team, away_team
            )
            if sel_key is None:
                continue

            tick_row = {
                "captured_at_utc": captured_at,
                "fixture_id": fixture_id,
                "betfair_event_id": event_id,
                "betfair_market_id": cat.market_id,
                "market_id": our_market_id,
                "market_key": market_key,
                "line": line,
                "selection_key": sel_key,
                "back_price": float(back_price) if back_price else None,
                "back_size": float(back_size) if back_size else None,
                "lay_price": float(lay_price) if lay_price else None,
                "lay_size": float(lay_size) if lay_size else None,
                "market_status": market_status,
                "runner_status": runner_status,
                "total_matched_market": float(total_matched) if total_matched else None,
                "league_id": league_id,
                "competition_id": comp_id,
                "home_team": home_team,
                "away_team": away_team,
            }
            self._persist_tick(run_id, tick_row)
            self.stats.ticks_captured += 1

            liquid = (back_size or 0) >= self.cfg.min_back_size or (
                lay_size or 0
            ) >= self.cfg.min_back_size
            if liquid:
                self.stats.liquid_runners_n += 1

            if self.cfg.mode == "CAPTURE_ONLY":
                continue
            if fixture_id is None:
                self._bump_skip("fixture_unmapped")
                continue

            fair, ref_source, age_hours = fetch_static_reference(
                self.conn, fixture_id, our_market_id, line
            )
            if fair is None or sel_key not in fair:
                self._bump_skip("reference_unavailable")
                continue
            fair_prob = fair[sel_key]
            fair_odds = 1.0 / fair_prob if fair_prob > 0 else None
            if not back_price:
                self._bump_skip("no_back_price")
                continue
            edge = fair_prob * float(back_price) - 1.0
            eligible, skip = guardrail_eligible(
                market_status=market_status,
                runner_status=runner_status,
                back_size=back_size,
                offered_odds=float(back_price),
                edge=edge,
                minutes_to_kickoff=minutes_to_kickoff,
                league_id=league_id,
                cfg=self.cfg,
            )
            if not eligible:
                self._bump_skip(skip or "ineligible")
                continue

            reason_not_conf = "delayed_key"
            if age_hours is not None and age_hours > 24:
                reason_not_conf = "stale_reference_or_delayed_key"
            self._persist_candidate(
                run_id,
                tick_row,
                edge=edge,
                fair_prob=fair_prob,
                fair_odds=fair_odds or 0.0,
                reference_source=ref_source or "unknown",
                reason_not_confirmable=reason_not_conf,
                kickoff_utc=kickoff,
            )
            self.stats.candidates_created += 1

    @staticmethod
    def _normalize_selection(
        market_type: str,
        name: str,
        market_id: int,
        home_team: str | None,
        away_team: str | None,
    ) -> str | None:
        lower = (name or "").strip().lower()
        if market_id == 1:
            if lower in {"the draw", "draw"}:
                return "draw"
            if home_team and lower == home_team.lower():
                return "home"
            if away_team and lower == away_team.lower():
                return "away"
            return None
        if market_id == 5:
            if "over" in lower:
                return "over"
            if "under" in lower:
                return "under"
            return None
        return None

    def _track_liquid_markets(self, books: Iterable[Any]) -> None:
        for book in books:
            market_liquid = False
            for runner in getattr(book, "runners", []) or []:
                ex = getattr(runner, "ex", None)
                atb = getattr(ex, "available_to_back", None) or [] if ex else []
                atl = getattr(ex, "available_to_lay", None) or [] if ex else []
                bsz = atb[0].size if atb else None
                lsz = atl[0].size if atl else None
                if (bsz and bsz >= self.cfg.min_back_size) or (
                    lsz and lsz >= self.cfg.min_back_size
                ):
                    market_liquid = True
                    break
            if market_liquid:
                self.stats.liquid_markets_n += 1

    def run_loop(self, run_id: int, mapping: dict[int, int]) -> str:
        start = time.monotonic()
        deadline = start + self.cfg.duration_sec
        loop_idx = 0
        while True:
            now_mono = time.monotonic()
            if now_mono >= deadline:
                break
            loop_idx += 1
            t0 = time.perf_counter()
            try:
                catalogues = _fetch_catalogue(
                    self.client,
                    list(mapping.keys()),
                    self.cfg.hours_ahead,
                )
                market_ids = [c.market_id for c in catalogues]
                cat_by_id = {c.market_id: c for c in catalogues}
                runner_meta_by_market: dict[str, dict[int, dict[str, Any]]] = {}
                for c in catalogues:
                    rm: dict[int, dict[str, Any]] = {}
                    for r in (c.runners or []) if c.runners else []:
                        rm[int(r.selection_id)] = {"name": r.runner_name}
                    runner_meta_by_market[c.market_id] = rm

                books = _fetch_books(self.client, market_ids) if market_ids else []
                self._track_liquid_markets(books)
                for book in books:
                    cat = cat_by_id.get(book.market_id)
                    if not cat:
                        continue
                    self._process_runner(
                        run_id,
                        cat,
                        book,
                        runner_meta_by_market.get(book.market_id, {}),
                        mapping,
                    )
                self.conn.commit()
            except Exception as exc:
                self.stats.errors.append(
                    {"loop": loop_idx, "error_class": type(exc).__name__}
                )
            latency = (time.perf_counter() - t0) * 1000.0
            self.stats.loop_latencies_ms.append(round(latency, 1))
            self.stats.loops_completed += 1

            # SAFETY: hard fail if anything is confirmable
            self.stats.confirmable_candidates = int(
                self.conn.execute(
                    "SELECT COUNT(*) FROM opportunity_candidates WHERE run_id=? AND is_confirmable=1",
                    (run_id,),
                ).fetchone()[0]
            )
            if self.stats.confirmable_candidates > 0:
                return "UNSAFE_CONFIRMABLE"

            elapsed = time.monotonic() - start
            next_tick = start + loop_idx * self.cfg.loop_interval_sec
            sleep_for = max(0.0, next_tick - time.monotonic())
            if elapsed + sleep_for >= self.cfg.duration_sec:
                break
            time.sleep(sleep_for)
        return "DONE"


# ---------------------------------------------------------------------------
# Smoke report
# ---------------------------------------------------------------------------


def _build_summary(stats: ScannerStats, cfg: ScannerConfig) -> dict[str, Any]:
    lat = stats.loop_latencies_ms
    return {
        "mode": cfg.mode,
        "app_key_type": APP_KEY_TYPE,
        "source": SCANNER_SOURCE,
        "loops_completed": stats.loops_completed,
        "ticks_captured": stats.ticks_captured,
        "unique_events": len(stats.unique_events),
        "unique_markets": len(stats.unique_markets),
        "unique_runners": len(stats.unique_runners),
        "markets_by_type": stats.markets_by_type,
        "runners_with_back_price": stats.runners_with_back_price,
        "runners_with_back_size": stats.runners_with_back_size,
        "runners_with_lay_price": stats.runners_with_lay_price,
        "runners_with_lay_size": stats.runners_with_lay_size,
        "liquid_runners_n": stats.liquid_runners_n,
        "liquid_markets_n": stats.liquid_markets_n,
        "candidates_created": stats.candidates_created,
        "confirmable_candidates": stats.confirmable_candidates,
        "expired_candidates": 0,
        "skipped": stats.skipped,
        "loop_latency_ms_avg": round(sum(lat) / len(lat), 1) if lat else None,
        "loop_latency_ms_max": max(lat) if lat else None,
        "errors": stats.errors,
        "min_edge": cfg.min_edge,
        "max_edge": cfg.max_edge,
        "min_odds": cfg.min_odds,
        "max_odds": cfg.max_odds,
        "min_back_size": cfg.min_back_size,
        "min_minutes_to_kickoff": cfg.min_minutes_to_kickoff,
        "duration_sec": cfg.duration_sec,
        "loop_interval_sec": cfg.loop_interval_sec,
        "hours_ahead": cfg.hours_ahead,
    }


def _decide_verdict(
    summary: dict[str, Any],
    schema_ok: bool,
    login_ok: bool,
    has_markets: bool,
    unsafe: bool,
) -> dict[str, Any]:
    if not schema_ok:
        return {"verdict": "SHADOW_SCHEMA_FAILED", "reason": "ensure_schema failed"}
    if not login_ok:
        return {"verdict": "SHADOW_AUTH_FAILED", "reason": "betfair login failed"}
    if unsafe or summary["confirmable_candidates"] > 0:
        return {
            "verdict": "SHADOW_UNSAFE_CONFIRMABLE_CREATED",
            "reason": "confirmable candidate created with delayed key — fatal",
        }
    if not has_markets or summary["unique_markets"] == 0:
        return {"verdict": "SHADOW_CAPTURE_NO_MARKETS", "reason": "no markets found"}
    return {
        "verdict": "SHADOW_CAPTURE_OK",
        "reason": (
            f"{summary['ticks_captured']} ticks across {summary['unique_markets']} markets / "
            f"{summary['unique_events']} events, no confirmable candidates (delayed key)."
        ),
    }


def _write_smoke_report(
    out_dir: Path,
    run_id: int,
    summary: dict[str, Any],
    verdict: dict[str, Any],
) -> dict[str, str]:
    out_dir = (Path.cwd() / out_dir) if not out_dir.is_absolute() else out_dir
    allowed = (Path.cwd() / ALLOWED_OUT_DIR).resolve()
    if not str(out_dir.resolve()).startswith(str(allowed)):
        raise ValueError(f"out_dir debe estar bajo {ALLOWED_OUT_DIR}")
    out_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    payload = {
        "generated_at_utc": _utcnow_str(),
        "run_id": run_id,
        "verdict": verdict,
        "summary": summary,
        "limitations": [
            "app_key_type=delayed — Betfair entrega cuotas con retraso; NO usar para dinero real.",
            "is_confirmable forzado a 0 por CHECK constraint y por código.",
            "No se invoca placeOrders/cancelOrders/replaceOrders/updateOrders.",
            "Sólo escribe en tablas opportunity_* — paper_bets/shadow_bets/bankroll_ledger intactos.",
            "CAPTURE_ONLY: no genera candidates; sólo persiste ticks.",
            "SHADOW_WITH_STATIC_REFERENCE: usa última snapshot Pinnacle local, marcada stale si >24h.",
            "Süper Lig (203) excluida (no está en Betfair).",
            "Sin live betting; pre-match con kickoff >= min_minutes_to_kickoff.",
        ],
    }
    json_path = out_dir / f"betfair_shadow_scanner_smoke_{ts}.json"
    md_path = out_dir / f"betfair_shadow_scanner_smoke_{ts}.md"
    json_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False))
    md_path.write_text(_render_md(payload))
    return {"json": str(json_path), "md": str(md_path)}


def _render_md(p: dict[str, Any]) -> str:
    s = p["summary"]
    v = p["verdict"]
    lines = [
        "# Betfair Shadow Scanner v0 — Smoke Report\n",
        f"- generated_at_utc: `{p['generated_at_utc']}`",
        f"- run_id: `{p['run_id']}`",
        f"- mode: `{s['mode']}` | app_key_type: `{s['app_key_type']}` | source: `{s['source']}`\n",
        "## Verdict\n",
        f"**{v['verdict']}** — {v['reason']}\n",
        "## Summary\n```json",
        json.dumps(s, indent=2),
        "```\n",
        "## Limitations\n",
    ]
    for lim in p["limitations"]:
        lines.append(f"- {lim}")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def _safety_check_tables_written(
    conn: sqlite3.Connection, before: set[str]
) -> set[str]:
    """Return any non-opportunity tables that newly appeared (must be empty)."""
    after = {
        r[0]
        for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    new = after - before
    forbidden_new = {t for t in new if not t.startswith("opportunity_")}
    return forbidden_new


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default="database/avenor.db")
    parser.add_argument("--out-dir", default="docs/audit_artifacts")
    parser.add_argument("--duration-sec", type=int, default=120)
    parser.add_argument("--loop-interval-sec", type=int, default=30)
    parser.add_argument("--hours-ahead", type=int, default=48)
    parser.add_argument(
        "--mode",
        choices=("CAPTURE_ONLY", "SHADOW_WITH_STATIC_REFERENCE"),
        default="CAPTURE_ONLY",
    )
    parser.add_argument("--min-edge", type=float, default=0.06)
    parser.add_argument("--max-edge", type=float, default=0.10)
    parser.add_argument("--min-odds", type=float, default=1.40)
    parser.add_argument("--max-odds", type=float, default=6.00)
    parser.add_argument("--min-back-size", type=float, default=100.0)
    parser.add_argument("--dry-run-schema", action="store_true")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s | %(message)s"
    )
    cfg = ScannerConfig(
        mode=args.mode,
        duration_sec=args.duration_sec,
        loop_interval_sec=args.loop_interval_sec,
        hours_ahead=args.hours_ahead,
        min_edge=args.min_edge,
        max_edge=args.max_edge,
        min_odds=args.min_odds,
        max_odds=args.max_odds,
        min_back_size=args.min_back_size,
    )

    conn = sqlite3.connect(args.db)
    conn.execute("PRAGMA foreign_keys=ON")
    schema_ok = False
    login_ok = False
    has_markets = False
    unsafe = False
    summary: dict[str, Any] = {}

    tables_before = {
        r[0]
        for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    try:
        created = ensure_schema(conn)
        schema_ok = True
        logger.info("Schema ensured. Tables present: %s", created)
        if args.dry_run_schema:
            verdict = {
                "verdict": "SHADOW_CAPTURE_OK",
                "reason": "dry_run_schema only — no scan executed",
            }
            stats = ScannerStats()
            summary = _build_summary(stats, cfg)
            paths = _write_smoke_report(Path(args.out_dir), -1, summary, verdict)
            print(f"Wrote {paths['json']}")
            print(f"Wrote {paths['md']}")
            return 0

        client = _get_client()
        login_ok = True
        mapping = _discover_mapping(client)
        logger.info(
            "Discovered %d competition mappings (Süper Lig excluded)", len(mapping)
        )
        has_markets = bool(mapping)

        scanner = ShadowScanner(conn, cfg, client=client)
        run_id = scanner.create_run()
        scan_result = scanner.run_loop(run_id, mapping)
        summary = _build_summary(scanner.stats, cfg)
        unsafe = scan_result == "UNSAFE_CONFIRMABLE"
        verdict = _decide_verdict(summary, schema_ok, login_ok, has_markets, unsafe)
        scanner.finalize_run(
            run_id, verdict["verdict"], {"summary": summary, "verdict": verdict}
        )
        try:
            client.logout()
        except Exception:
            pass
    except Exception as exc:
        if not login_ok:
            verdict = {
                "verdict": "SHADOW_AUTH_FAILED",
                "reason": f"login error: {type(exc).__name__}",
            }
        else:
            verdict = {
                "verdict": "SHADOW_CAPTURE_NO_MARKETS",
                "reason": f"runtime error: {type(exc).__name__}",
            }
        if not summary:
            summary = _build_summary(ScannerStats(), cfg)
        run_id = -1
    finally:
        forbidden_new = _safety_check_tables_written(conn, tables_before)
        if forbidden_new:
            logger.error(
                "SAFETY: non-opportunity tables created during run: %s", forbidden_new
            )
        conn.close()

    paths = _write_smoke_report(Path(args.out_dir), run_id, summary, verdict)
    print(f"Wrote {paths['json']}")
    print(f"Wrote {paths['md']}")
    print(f"Verdict: {verdict['verdict']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
