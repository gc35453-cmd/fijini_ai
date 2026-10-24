#!/usr/bin/env python3
"""
Compute Stage-B prematch value signals (multi-league, configurable via --league-id).

Stage-B is model-based and execution-bookmaker based:
- Snapshot scope is sourced from odds_snapshots (api_football, bookmaker_id=11 by default).
- Per fixture, probabilities come from the same value-report logic used by
  /papertrade/value-report.
- No external baseline bookmaker is required.
"""

from __future__ import annotations

import argparse
import math
import os
import sqlite3
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple

from backend.papertrade_scope import REF_BOOKMAKER_ID, TARGET_MARKET_IDS
from backend.services.value_report_service import (
    REQUIRED_SELECTIONS_BY_MARKET,
    build_value_report,
)

from backend.config import DATA_SOURCE_MODE
from backend.devig import power_devig, proportional_devig

EXEC_BOOKMAKER_ID = 11
EXEC_BOOKMAKER_NAME = "1xBet"
REF_BOOKMAKER_NAME = "Pinnacle" # Will be ignored/overridden if on free tier
DEFAULT_EXEC_BOOKMAKER_IDS = (EXEC_BOOKMAKER_ID,)

EXEC_BOOKMAKER_NAME_BY_ID: Dict[int, str] = {
    4: "Pinnacle",
    11: "1xBet",
    100: "Betfair Exchange",
}

# Per-execution-bookmaker odds source. Bookmakers not listed here fall back to the
# global `source` parameter (backwards compatibility).
EXEC_BOOKMAKER_SOURCE_BY_ID: Dict[int, str] = {
    4: "api_football",
    11: "api_football",
    100: "betfair_exchange",
}

# Pinnacle sharp-reference probabilities always come from api_football, regardless
# of which execution bookmaker is being scored.
REF_BOOKMAKER_SOURCE = "api_football"


def _exec_bookmaker_name(exec_id: int) -> str:
    return EXEC_BOOKMAKER_NAME_BY_ID.get(int(exec_id), f"bookmaker_{int(exec_id)}")


def _exec_bookmaker_source(exec_id: int, fallback_source: str) -> str:
    return EXEC_BOOKMAKER_SOURCE_BY_ID.get(int(exec_id), str(fallback_source))


def _resolve_exec_source_pairs(
    exec_ids: Iterable[int],
    fallback_source: str,
) -> Tuple[Tuple[int, str], ...]:
    seen: set = set()
    pairs: List[Tuple[int, str]] = []
    for raw_id in exec_ids:
        exec_id = int(raw_id)
        effective_source = _exec_bookmaker_source(exec_id, fallback_source)
        key = (exec_id, effective_source)
        if key in seen:
            continue
        seen.add(key)
        pairs.append(key)
    return tuple(pairs)


SOURCE_ACTIVE = DATA_SOURCE_MODE
STAGE_B_REF_NOTE = "stage-b+ref: model EV + Pinnacle-derived edge"
STAGE_B_NOTE = "stage-b: model EV (no ref bookmaker)"

LEAGUE_ID = int(os.getenv("LEAGUE_ID", "78"))
SEASON = int(os.getenv("SEASON", "2025"))
MARKET_IDS: Tuple[int, ...] = tuple(int(x) for x in TARGET_MARKET_IDS)
MARKET_NAME_BY_ID: Dict[int, str] = {
    1: "Match Winner",
    5: "Goals Over/Under",
    8: "Both Teams Score",
    10: "Double Chance",
    31: "Asian Handicap",
    45: "Corners Over/Under",
    80: "Cards Over/Under",
}
MARKET_IDS_REQUIRING_REF_NOVIG: Tuple[int, ...] = (1, 5, 8, 10, 31, 45, 80)


def utc_now_z() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def utc_today_iso() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def ensure_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS prematch_value_signals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            snapshot_date TEXT NOT NULL,
            fixture_id INTEGER NOT NULL,
            league_id INTEGER NOT NULL,
            season INTEGER NOT NULL,
            kickoff_utc TEXT,
            home_team TEXT,
            away_team TEXT,
            status TEXT,
            goals_home INTEGER,
            goals_away INTEGER,

            market_id INTEGER NOT NULL,
            market_name TEXT NOT NULL,
            selection TEXT NOT NULL,

            bookmaker_ref_id INTEGER NOT NULL,
            bookmaker_ref_name TEXT NOT NULL,
            bookmaker_exec_id INTEGER NOT NULL,
            bookmaker_exec_name TEXT NOT NULL,

            odd_ref REAL,
            odd_exec REAL NOT NULL,

            p_ref_raw REAL,
            p_ref_novig REAL,
            fair_odds REAL,
            edge REAL,
            ev_market REAL,

            outcome INTEGER,
            computed_at_utc TEXT NOT NULL,
            note TEXT,

            UNIQUE(snapshot_date, fixture_id, market_id, selection, bookmaker_ref_id, bookmaker_exec_id)
        );
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_pvs_fixture_id ON prematch_value_signals (fixture_id);")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_pvs_snapshot_date ON prematch_value_signals (snapshot_date);")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_pvs_market_id ON prematch_value_signals (market_id);")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_pvs_snapshot_status ON prematch_value_signals (snapshot_date, status, market_id);")

    # Incremental schema migration: add model_prob, line, model_source columns.
    for col_def in (
        ("model_prob", "REAL"),
        ("line", "REAL"),
        ("model_source", "TEXT"),
    ):
        try:
            conn.execute(f"ALTER TABLE prematch_value_signals ADD COLUMN {col_def[0]} {col_def[1]}")
        except sqlite3.OperationalError as e:
            if "duplicate column" in str(e).lower():
                continue
            raise

    conn.commit()


def _snapshot_prefix(value: str) -> str:
    normalized = str(value or "").strip()
    if not normalized:
        return ""
    return normalized[:10]


MAX_SNAPSHOT_AGE_DAYS = 3  # 72h tolerance window for prematch async ops


def _validate_operational_snapshot_date(
    snapshot_date: str,
    *,
    now_utc: Optional[datetime] = None,
) -> str:
    snapshot_prefix = _snapshot_prefix(snapshot_date)
    if not snapshot_prefix:
        raise SystemExit("Missing snapshot_date. Expected YYYY-MM-DD.")
    try:
        snap_date = datetime.strptime(snapshot_prefix, "%Y-%m-%d").date()
    except ValueError as exc:
        raise SystemExit(f"Invalid snapshot_date: {snapshot_date!r}. Expected YYYY-MM-DD.") from exc

    today = now_utc.date() if now_utc is not None else datetime.now(timezone.utc).date()
    age_days = (today - snap_date).days

    if age_days < 0:
        raise SystemExit(
            f"Invalid snapshot_date: {snapshot_prefix!r} is in the future (today={today.isoformat()})."
        )
    if age_days > MAX_SNAPSHOT_AGE_DAYS:
        raise SystemExit(
            f"Stale snapshot_date: {snapshot_prefix!r} is {age_days} days old "
            f"(max allowed={MAX_SNAPSHOT_AGE_DAYS}). Aborting to avoid stale odds."
        )

    if age_days > 0:
        print(f"[WARN] Using odds from {snapshot_prefix} ({age_days}d old). Today is {today.isoformat()}.")
    else:
        print(f"[INFO] Snapshot date {snapshot_prefix} matches today. Odds age: 0d.")

    return snapshot_prefix


def _snapshot_prefix_from_timestamp(value: Any) -> Optional[str]:
    if value is None:
        return None
    normalized = str(value).strip()
    if len(normalized) < 10:
        return None
    return normalized[:10]


def _resolve_exec_ids(
    *,
    exec_book_id: int,
    exec_book_ids: Optional[Iterable[int]],
) -> Tuple[int, ...]:
    raw_ids = tuple(int(x) for x in exec_book_ids) if exec_book_ids is not None else (int(exec_book_id),)
    deduped: List[int] = []
    seen: set[int] = set()
    for book_id in raw_ids:
        if book_id <= 0 or book_id in seen:
            continue
        deduped.append(book_id)
        seen.add(book_id)
    if EXEC_BOOKMAKER_ID not in seen:
        deduped.insert(0, EXEC_BOOKMAKER_ID)
        seen.add(EXEC_BOOKMAKER_ID)
    if not deduped:
        raise ValueError("At least one execution bookmaker ID is required.")
    return tuple(deduped)


def get_latest_snapshot_date(
    conn: sqlite3.Connection,
    exec_book_ids: Optional[Iterable[int]] = None,
    source: str = SOURCE_ACTIVE,
) -> Optional[str]:
    resolved_exec_ids = _resolve_exec_ids(exec_book_id=EXEC_BOOKMAKER_ID, exec_book_ids=exec_book_ids)
    pairs = _resolve_exec_source_pairs(resolved_exec_ids, str(source))
    if not pairs:
        return None
    pair_conditions = " OR ".join("(bookmaker_id = ? AND source = ?)" for _ in pairs)
    flat_pair_params: List[Any] = []
    for bid, src in pairs:
        flat_pair_params.extend([bid, src])
    market_placeholders = ",".join("?" for _ in MARKET_IDS)
    row = conn.execute(
        f"""
        SELECT MAX(captured_at_utc) AS max_captured_at_utc
        FROM odds_snapshots
        WHERE ({pair_conditions})
          AND market_id IN ({market_placeholders})
        """,
        (*flat_pair_params, *MARKET_IDS),
    ).fetchone()
    return _snapshot_prefix_from_timestamp(row[0]) if row else None


def fetch_target_fixture_meta(
    conn: sqlite3.Connection,
    *,
    snapshot_date: str,
    league_id: int,
    season: int,
    exec_book_ids: Iterable[int],
    source: str,
) -> Dict[int, Dict[str, Any]]:
    resolved_exec_ids = tuple(int(x) for x in exec_book_ids)
    if not resolved_exec_ids:
        return {}

    pairs = _resolve_exec_source_pairs(resolved_exec_ids, str(source))
    if not pairs:
        return {}

    pair_conditions = " OR ".join("(bookmaker_id = ? AND source = ?)" for _ in pairs)
    flat_pair_params: List[Any] = []
    for bid, src in pairs:
        flat_pair_params.extend([bid, src])
    market_placeholders = ",".join("?" for _ in MARKET_IDS)

    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        f"""
        SELECT
            fr.fixture_id,
            fr.league_id,
            fr.season,
            fr.kickoff_utc,
            fr.home_team,
            fr.away_team,
            fr.status,
            fr.goals_home,
            fr.goals_away
        FROM fixtures_results AS fr
        INNER JOIN (
            SELECT DISTINCT fixture_id
            FROM odds_snapshots
            WHERE captured_at_utc LIKE ?
              AND ({pair_conditions})
              AND market_id IN ({market_placeholders})
        ) AS scoped
            ON scoped.fixture_id = fr.fixture_id
        WHERE fr.league_id = ?
          AND fr.season = ?
        ORDER BY fr.kickoff_utc ASC, fr.fixture_id ASC
        """,
        (
            f"{snapshot_date}%",
            *flat_pair_params,
            *MARKET_IDS,
            int(league_id),
            int(season),
        ),
    ).fetchall()

    out: Dict[int, Dict[str, Any]] = {}
    for row in rows:
        fixture_id = int(row["fixture_id"])
        out[fixture_id] = {
            "fixture_id": fixture_id,
            "league_id": int(row["league_id"]),
            "season": int(row["season"]),
            "kickoff_utc": row["kickoff_utc"],
            "home_team": row["home_team"],
            "away_team": row["away_team"],
            "status": row["status"],
            "goals_home": row["goals_home"],
            "goals_away": row["goals_away"],
        }
    return out


def parse_bookmaker_ids(raw: str) -> Tuple[int, ...]:
    ids: List[int] = []
    seen = set()
    for token in (raw or "").split(","):
        token = token.strip()
        if not token:
            continue
        value = int(token)
        if value <= 0:
            raise ValueError("Bookmaker IDs must be positive integers.")
        if value in seen:
            continue
        ids.append(value)
        seen.add(value)
    if not ids:
        raise ValueError("At least one execution bookmaker ID is required.")
    return tuple(ids)


def implied_prob(odd: float) -> Optional[float]:
    if odd is None:
        return None
    try:
        o = float(odd)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(o) or o <= 0.0:
        return None
    return 1.0 / o


def _to_float(value: Any) -> Optional[float]:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(parsed):
        return None
    return parsed


def _fallback_prob_from_row(row: sqlite3.Row) -> Optional[float]:
    p_ref_raw = _to_float(row["p_ref_raw"])
    if p_ref_raw is not None:
        return float(p_ref_raw)

    odd_ref = _to_float(row["odd_ref"])
    if odd_ref is not None and odd_ref > 0.0:
        p_from_odd_ref = implied_prob(odd_ref)
        if p_from_odd_ref is not None:
            return float(p_from_odd_ref)

    odd_exec = _to_float(row["odd_exec"])
    if odd_exec is not None and odd_exec > 0.0:
        p_from_odd_exec = implied_prob(odd_exec)
        if p_from_odd_exec is not None:
            return float(p_from_odd_exec)

    return None


def _normalization_candidate_from_row(row: sqlite3.Row) -> Optional[float]:
    candidate = _fallback_prob_from_row(row)
    if candidate is None or candidate <= 0.0:
        return None
    return float(candidate)


# Markets where odds vary by line and the Pinnacle reference must match
# the exact line of the execution odds (Over 3.5 vs Over 2.5 are different bets).
_LINE_AWARE_MARKET_IDS: frozenset = frozenset({5, 31, 45, 80})


def _line_key(market_id: int, line: Optional[float]) -> Optional[float]:
    """Normalise the line component of the lookup key.

    For line-aware markets (M5, M31, M45, M80) the line is part of the key.
    For other markets (M1, M8, M10) the line is irrelevant → always ``None``.
    """
    if int(market_id) in _LINE_AWARE_MARKET_IDS and line is not None:
        return float(line)
    return None


# Return type: keyed by (market_id, line_key) where line_key is None for
# non-line markets and a float for line-based markets.
PinnacleProbs = Dict[Tuple[int, Optional[float]], Dict[str, Dict[str, Optional[float]]]]


def load_pinnacle_devigged_probs(
    conn: sqlite3.Connection,
    fixture_id: int,
    source: str = SOURCE_ACTIVE,
) -> PinnacleProbs:
    """Load Pinnacle odds and return devigged probabilities per market+line/selection.

    Returns ``{(market_id, line_key): {selection_key: {"prob": float, "odds": float}}}``
    for every market+line combination where Pinnacle has a complete selection set.

    ``line_key`` is ``None`` for non-line markets (M1, M8, M10) and the actual
    float line for line-aware markets (M5, M31, M45, M80).
    """
    ref_book_id = int(REF_BOOKMAKER_ID)
    market_placeholders = ", ".join("?" for _ in MARKET_IDS)

    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        f"""
        SELECT market_id, selection_key, odds, captured_at_utc, line
        FROM odds_snapshots
        WHERE fixture_id = ?
          AND bookmaker_id = ?
          AND source = ?
          AND market_id IN ({market_placeholders})
        ORDER BY captured_at_utc DESC, id DESC
        """,
        (int(fixture_id), ref_book_id, str(source), *MARKET_IDS),
    ).fetchall()

    if not rows:
        return {}

    # Keep latest row per (market_id, line_key, selection_key)
    latest: Dict[Tuple[int, Optional[float], str], float] = {}
    for row in rows:
        mid = int(row["market_id"])
        sel = str(row["selection_key"]).strip().lower()
        lk = _line_key(mid, _to_float(row["line"]))
        key = (mid, lk, sel)
        if key not in latest:
            odds_val = _to_float(row["odds"])
            if odds_val is not None and odds_val > 0:
                latest[key] = odds_val

    # Collect all (market_id, line_key) combinations present
    market_line_keys: set = set()
    for mid, lk, _sel in latest:
        market_line_keys.add((mid, lk))

    # Group by (market_id, line_key), check completeness, devig
    result: PinnacleProbs = {}
    for mid, lk in market_line_keys:
        required_sels = REQUIRED_SELECTIONS_BY_MARKET.get(mid)
        if not required_sels:
            continue

        odds_by_sel: Dict[str, float] = {}
        for sel in required_sels:
            key = (mid, lk, sel)
            if key in latest:
                odds_by_sel[sel] = latest[key]

        if len(odds_by_sel) != len(required_sels):
            continue  # Incomplete market+line — skip

        # Devig via Power Method (corrects for favourite-longshot bias).
        implied_by_sel = {sel: 1.0 / odds for sel, odds in odds_by_sel.items()}
        if sum(implied_by_sel.values()) <= 0:
            continue

        devig_probs = power_devig(implied_by_sel)

        market_result: Dict[str, Dict[str, Optional[float]]] = {}
        for sel, odds_val in odds_by_sel.items():
            market_result[sel] = {"prob": devig_probs[sel], "odds": odds_val}
        result[(mid, lk)] = market_result

    return result


def backfill_missing_p_ref_novig(
    conn: sqlite3.Connection,
    market_ids: Iterable[int] = MARKET_IDS_REQUIRING_REF_NOVIG,
    *,
    commit: bool = True,
) -> int:
    normalized_market_ids = tuple(sorted({int(market_id) for market_id in market_ids if int(market_id) > 0}))
    if not normalized_market_ids:
        return 0

    placeholders = ", ".join("?" for _ in normalized_market_ids)
    previous_row_factory = conn.row_factory
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            f"""
            SELECT
                id,
                snapshot_date,
                fixture_id,
                market_id,
                bookmaker_ref_id,
                bookmaker_exec_id,
                odd_ref,
                odd_exec,
                p_ref_raw
            FROM prematch_value_signals
            WHERE market_id IN ({placeholders})
              AND p_ref_novig IS NULL
            ORDER BY
                snapshot_date ASC,
                fixture_id ASC,
                market_id ASC,
                bookmaker_ref_id ASC,
                bookmaker_exec_id ASC,
                id ASC
            """,
            normalized_market_ids,
        ).fetchall()
    finally:
        conn.row_factory = previous_row_factory

    if not rows:
        return 0

    grouped_rows: Dict[Tuple[str, int, int, int, int], List[sqlite3.Row]] = {}
    for row in rows:
        key = (
            str(row["snapshot_date"]),
            int(row["fixture_id"]),
            int(row["market_id"]),
            int(row["bookmaker_ref_id"]),
            int(row["bookmaker_exec_id"]),
        )
        grouped_rows.setdefault(key, []).append(row)

    updates: List[Tuple[float, int]] = []
    for group in grouped_rows.values():
        candidates_by_id: Dict[int, float] = {}
        candidate_sum = 0.0
        for row in group:
            row_id = int(row["id"])
            candidate = _normalization_candidate_from_row(row)
            if candidate is None:
                continue
            candidates_by_id[row_id] = float(candidate)
            candidate_sum += float(candidate)

        if candidate_sum > 0.0:
            for row in group:
                row_id = int(row["id"])
                candidate = candidates_by_id.get(row_id)
                if candidate is not None:
                    updates.append((float(candidate / candidate_sum), row_id))
                    continue

                fallback_prob = _fallback_prob_from_row(row)
                updates.append((float(fallback_prob) if fallback_prob is not None else 0.0, row_id))
            continue

        for row in group:
            row_id = int(row["id"])
            fallback_prob = _fallback_prob_from_row(row)
            updates.append((float(fallback_prob) if fallback_prob is not None else 0.0, row_id))

    if not updates:
        return 0

    before_changes = int(conn.total_changes)
    conn.executemany(
        """
        UPDATE prematch_value_signals
        SET p_ref_novig = ?
        WHERE id = ?
          AND p_ref_novig IS NULL
        """,
        updates,
    )
    if commit:
        conn.commit()
    return max(0, int(conn.total_changes) - before_changes)


def _line_label(line: Optional[float]) -> Optional[str]:
    if line is None:
        return None
    value = float(line)
    rounded = round(value)
    if abs(value - float(rounded)) < 1e-9:
        return str(int(rounded))
    return f"{value:.2f}".rstrip("0").rstrip(".")


def _selection_label(item: Dict[str, Any]) -> str:
    market_id = int(item.get("market_id"))
    selection_key = str(item.get("selection_key") or "").strip().lower()
    provider_selection = str(item.get("provider_selection") or "").strip()
    line = _to_float(item.get("line"))

    if market_id == 1:
        lookup = {"home": "Home", "draw": "Draw", "away": "Away"}
        return lookup.get(selection_key, provider_selection or selection_key or "Unknown")
    if market_id in (5, 45, 80):
        if selection_key in {"over", "under"}:
            side = "Over" if selection_key == "over" else "Under"
            line_text = _line_label(line)
            return f"{side} {line_text}" if line_text else (provider_selection or side)
    if market_id == 8:
        lookup = {"yes": "Yes", "no": "No"}
        return lookup.get(selection_key, provider_selection or selection_key or "Unknown")
    return provider_selection or selection_key or "Unknown"


def _market_name(market_id: int) -> str:
    return MARKET_NAME_BY_ID.get(int(market_id), f"Market {int(market_id)}")


def _coerce_model_prob(model_prob: Any, odd_exec: float) -> float:
    direct = _to_float(model_prob)
    if direct is not None and direct > 0.0:
        return min(direct, 1.0)

    implied = implied_prob(float(odd_exec))
    if implied is not None and implied > 0.0:
        return min(float(implied), 1.0)

    # Keep downstream fair_odds/edge/ev non-null even with malformed model outputs.
    return 1e-9


def _load_fixture_stat_totals(
    conn: sqlite3.Connection, fixture_id: int,
) -> Dict[str, Optional[int]]:
    """Load aggregated corners and yellow cards for a fixture."""
    try:
        row = conn.execute(
            """
            SELECT SUM(corner_kicks) AS total_corners,
                   SUM(yellow_cards) AS total_yellow_cards
            FROM fixture_statistics
            WHERE fixture_id = ?
              AND corner_kicks IS NOT NULL
              AND yellow_cards IS NOT NULL
            HAVING COUNT(*) = 2
            """,
            (int(fixture_id),),
        ).fetchone()
        if row:
            return {
                "total_corners": int(row[0]) if row[0] is not None else None,
                "total_yellow_cards": int(row[1]) if row[1] is not None else None,
            }
    except sqlite3.OperationalError:
        pass
    return {"total_corners": None, "total_yellow_cards": None}


def _parse_ou_selection_compute(selection: str) -> Tuple[Optional[str], Optional[float]]:
    """Parse 'Over 9.5' / 'Under 4.5' into (direction, line)."""
    parts = str(selection).strip().split()
    if len(parts) < 2:
        return None, None
    direction = parts[0].lower()
    if direction not in ("over", "under"):
        return None, None
    try:
        line = float(parts[1])
    except (ValueError, IndexError):
        return None, None
    return direction, line


def outcome_for_selection(
    market_id: int,
    selection: str,
    goals_home: Optional[int],
    goals_away: Optional[int],
    status: Optional[str],
    *,
    total_corners: Optional[int] = None,
    total_yellow_cards: Optional[int] = None,
) -> Optional[int]:
    if not status or str(status).strip().upper() not in ("FT", "AET", "PEN"):
        return None

    if market_id == 1:
        if goals_home is None or goals_away is None:
            return None
        g_home, g_away = int(goals_home), int(goals_away)
        if selection == "Home":
            return 1 if g_home > g_away else 0
        if selection == "Draw":
            return 1 if g_home == g_away else 0
        if selection == "Away":
            return 1 if g_home < g_away else 0
        return None

    if market_id == 5:
        if goals_home is None or goals_away is None:
            return None
        total = int(goals_home) + int(goals_away)
        direction, line = _parse_ou_selection_compute(selection)
        if direction is not None and line is not None:
            # Integer line push: total == line → void.
            if abs(line - round(line)) < 1e-9 and total == int(round(line)):
                return None
            if direction == "over":
                return 1 if total > line else 0
            return 1 if total < line else 0
        # Legacy hardcoded fallback
        if selection == "Over 2.5":
            return 1 if total >= 3 else 0
        if selection == "Under 2.5":
            return 1 if total <= 2 else 0
        return None

    if market_id == 8:
        if goals_home is None or goals_away is None:
            return None
        btts = int(goals_home) > 0 and int(goals_away) > 0
        if selection == "Yes":
            return 1 if btts else 0
        if selection == "No":
            return 1 if not btts else 0
        return None

    if market_id == 45:
        if total_corners is None:
            return None
        direction, line = _parse_ou_selection_compute(selection)
        if direction is None or line is None:
            return None
        # Integer line push: total == line → void.
        if abs(line - round(line)) < 1e-9 and int(total_corners) == int(round(line)):
            return None
        if direction == "over":
            return 1 if int(total_corners) > line else 0
        return 1 if int(total_corners) < line else 0

    if market_id == 80:
        if total_yellow_cards is None:
            return None
        direction, line = _parse_ou_selection_compute(selection)
        if direction is None or line is None:
            return None
        if abs(line - round(line)) < 1e-9 and int(total_yellow_cards) == int(round(line)):
            return None
        if direction == "over":
            return 1 if int(total_yellow_cards) > line else 0
        return 1 if int(total_yellow_cards) < line else 0

    return None


def compute_and_upsert(
    conn: sqlite3.Connection,
    snapshot_date: str,
    league_id: int = LEAGUE_ID,
    season: int = SEASON,
    exec_book_id: int = EXEC_BOOKMAKER_ID,
    exec_book_ids: Optional[Iterable[int]] = None,
    source: str = SOURCE_ACTIVE,
) -> Dict[str, Any]:
    ensure_schema(conn)
    snapshot_prefix = _snapshot_prefix(snapshot_date)
    if not snapshot_prefix:
        raise ValueError("snapshot_date must be a non-empty UTC date prefix (YYYY-MM-DD).")

    resolved_exec_ids = _resolve_exec_ids(exec_book_id=int(exec_book_id), exec_book_ids=exec_book_ids)
    fixture_meta = fetch_target_fixture_meta(
        conn=conn,
        snapshot_date=snapshot_prefix,
        league_id=league_id,
        season=season,
        exec_book_ids=resolved_exec_ids,
        source=str(source),
    )

    computed_at = utc_now_z()
    upserts = 0

    ref_hits = 0

    for fid in sorted(fixture_meta.keys()):
        meta = fixture_meta[fid]
        kickoff_utc = meta.get("kickoff_utc")
        home_team = meta.get("home_team")
        away_team = meta.get("away_team")
        status = meta.get("status")
        goals_home = meta.get("goals_home")
        goals_away = meta.get("goals_away")
        fixture_stat_totals = _load_fixture_stat_totals(conn, int(fid))

        # Pinnacle sharp-reference always comes from api_football, NOT from the
        # execution bookmaker's source (Betfair has no Pinnacle odds).
        pinnacle_probs = load_pinnacle_devigged_probs(conn, int(fid), source=REF_BOOKMAKER_SOURCE)

        for exec_id in resolved_exec_ids:
            exec_id_int = int(exec_id)
            exec_name = _exec_bookmaker_name(exec_id_int)
            per_exec_source = _exec_bookmaker_source(exec_id_int, str(source))
            report = build_value_report(
                conn=conn,
                fixture_id=int(fid),
                bookmaker_id=exec_id_int,
                source=per_exec_source,
                prefer_is_closing=False,
                min_prob=0.0,
            )
            items = list(report.get("items") or [])
            if not items:
                continue

            for item in items:
                odd_exec = _to_float(item.get("odds"))
                if odd_exec is None or odd_exec <= 0.0:
                    continue

                market_id = int(item["market_id"])
                selection = _selection_label(item)
                selection_key = str(item.get("selection_key") or "").strip().lower()
                model_prob = _coerce_model_prob(item.get("model_prob"), float(odd_exec))
                item_line = _to_float(item.get("line"))
                item_model_source = str(item.get("model_source") or "")

                # ev_market: always model-based
                ev_market = _to_float(item.get("ev"))
                if ev_market is None:
                    ev_market = float(model_prob) * float(odd_exec) - 1.0

                # Check if Pinnacle data is available for this market/selection/line
                pinnacle_market = pinnacle_probs.get(
                    (market_id, _line_key(market_id, item_line)), {}
                )
                pinnacle_sel = pinnacle_market.get(selection_key)

                if pinnacle_sel is not None and pinnacle_sel.get("prob"):
                    # Pinnacle available: edge = market edge (exec vs Pinnacle fair)
                    ref_prob = float(pinnacle_sel["prob"])
                    ref_odds = float(pinnacle_sel["odds"])
                    ref_fair_odds = 1.0 / ref_prob
                    edge = float(odd_exec) / ref_fair_odds - 1.0
                    p_ref_raw = 1.0 / ref_odds  # raw implied (not devigged)
                    p_ref_novig = ref_prob  # devigged
                    odd_ref = ref_odds
                    ref_book_id = int(REF_BOOKMAKER_ID)
                    ref_book_name = REF_BOOKMAKER_NAME
                    fair_odds = ref_fair_odds
                    reason = str(item.get("reason") or "").strip()
                    note = STAGE_B_REF_NOTE if not reason else f"{STAGE_B_REF_NOTE}; {reason}"
                    ref_hits += 1
                else:
                    # Pinnacle not available: fallback to model-based (self-ref per exec bookmaker)
                    fair_odds = 1.0 / float(model_prob)
                    edge = float(odd_exec) / fair_odds - 1.0
                    p_ref_raw = float(model_prob)
                    p_ref_novig = float(model_prob)
                    odd_ref = None
                    ref_book_id = exec_id_int
                    ref_book_name = exec_name
                    reason = str(item.get("reason") or "").strip()
                    note = STAGE_B_NOTE if not reason else f"{STAGE_B_NOTE}; {reason}"

                outc = outcome_for_selection(
                    market_id=market_id,
                    selection=selection,
                    goals_home=goals_home,
                    goals_away=goals_away,
                    status=status,
                    total_corners=fixture_stat_totals.get("total_corners"),
                    total_yellow_cards=fixture_stat_totals.get("total_yellow_cards"),
                )

                conn.execute(
                    """
                    INSERT INTO prematch_value_signals (
                        snapshot_date, fixture_id, league_id, season,
                        kickoff_utc, home_team, away_team, status, goals_home, goals_away,
                        market_id, market_name, selection,
                        bookmaker_ref_id, bookmaker_ref_name, bookmaker_exec_id, bookmaker_exec_name,
                        odd_ref, odd_exec,
                        p_ref_raw, p_ref_novig, fair_odds, edge, ev_market,
                        outcome, computed_at_utc, note,
                        model_prob, line, model_source
                    ) VALUES (
                        ?, ?, ?, ?,
                        ?, ?, ?, ?, ?, ?,
                        ?, ?, ?,
                        ?, ?, ?, ?,
                        ?, ?,
                        ?, ?, ?, ?, ?,
                        ?, ?, ?,
                        ?, ?, ?
                    )
                    ON CONFLICT(snapshot_date, fixture_id, market_id, selection, bookmaker_ref_id, bookmaker_exec_id)
                    DO UPDATE SET
                        kickoff_utc=excluded.kickoff_utc,
                        home_team=excluded.home_team,
                        away_team=excluded.away_team,
                        status=excluded.status,
                        goals_home=excluded.goals_home,
                        goals_away=excluded.goals_away,
                        odd_ref=excluded.odd_ref,
                        odd_exec=excluded.odd_exec,
                        p_ref_raw=excluded.p_ref_raw,
                        p_ref_novig=excluded.p_ref_novig,
                        fair_odds=excluded.fair_odds,
                        edge=excluded.edge,
                        ev_market=excluded.ev_market,
                        outcome=excluded.outcome,
                        computed_at_utc=excluded.computed_at_utc,
                        note=excluded.note,
                        model_prob=excluded.model_prob,
                        line=excluded.line,
                        model_source=excluded.model_source
                    """,
                    (
                        snapshot_prefix,
                        int(fid),
                        int(meta.get("league_id") or league_id),
                        int(meta.get("season") or season),
                        kickoff_utc,
                        home_team,
                        away_team,
                        status,
                        goals_home,
                        goals_away,
                        market_id,
                        _market_name(market_id),
                        selection,
                        ref_book_id,
                        ref_book_name,
                        exec_id_int,
                        exec_name,
                        odd_ref,
                        float(odd_exec),
                        float(p_ref_raw),
                        float(p_ref_novig),
                        float(fair_odds),
                        float(edge),
                        float(ev_market),
                        outc,
                        computed_at,
                        note,
                        float(model_prob),
                        item_line,
                        item_model_source,
                    ),
                )
                upserts += 1

    rows_backfilled = backfill_missing_p_ref_novig(
        conn,
        market_ids=MARKET_IDS_REQUIRING_REF_NOVIG,
        commit=False,
    )
    conn.commit()
    return {
        "snapshot_date": snapshot_prefix,
        "fixtures_seen": len(fixture_meta),
        "rows_upserted": upserts,
        "rows_with_pinnacle_ref": ref_hits,
        "rows_backfilled": rows_backfilled,
        "computed_at_utc": computed_at,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=os.getenv("DATABASE_PATH", "database/avenor.db"))
    ap.add_argument(
        "--snapshot-date",
        default=None,
        help="Snapshot date in YYYY-MM-DD. If omitted, latest available snapshot is used and must match UTC today.",
    )
    ap.add_argument(
        "--exec-bookmaker-ids",
        default=os.getenv("EXEC_BOOKMAKER_IDS", ",".join(str(x) for x in DEFAULT_EXEC_BOOKMAKER_IDS)),
        help='Comma-separated execution bookmaker IDs (example: "11,8,2").',
    )
    ap.add_argument("--league-id", type=int, default=LEAGUE_ID, help="League ID (default: LEAGUE_ID env or 78)")
    ap.add_argument("--season", type=int, default=SEASON, help="Season year (default: SEASON env or 2025)")
    args = ap.parse_args()
    exec_book_ids = parse_bookmaker_ids(args.exec_bookmaker_ids)

    with sqlite3.connect(args.db) as conn:
        snapshot = _snapshot_prefix(args.snapshot_date) if args.snapshot_date else get_latest_snapshot_date(
            conn,
            exec_book_ids=exec_book_ids,
            source=SOURCE_ACTIVE,
        )
        if not snapshot:
            raise SystemExit("No snapshot_date found in odds_snapshots for source=api_football.")
        snapshot = _validate_operational_snapshot_date(snapshot)
        summary = compute_and_upsert(
            conn, snapshot_date=snapshot,
            league_id=args.league_id, season=args.season,
            exec_book_ids=exec_book_ids,
        )
        print("summary " + " ".join(f"{k}={v}" for k, v in summary.items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
