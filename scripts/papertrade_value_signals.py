#!/usr/bin/env python3
"""
Paper trading loop for prematch value signals.

Flow:
1) Pick candidates from prematch_value_signals (status=NS) into paper_bets.
2) Settle pending paper bets once fixtures_results reaches status=FT.
3) Print ROI summary and market/bookmaker breakdown.
"""

from __future__ import annotations

import argparse
import logging
import math
import os
import re
import sqlite3
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple

from backend.services.fixture_statistics_service import ensure_fixture_statistics_schema

log = logging.getLogger(__name__)

FINAL_STATUSES: set[str] = {"FT", "AET", "PEN"}
# All markets now active for picks. Markets 45 (Corners) and 80 (Cards)
# have dedicated ML models trained on anchor lines (9.5 / 4.5).
# Markets 10 (DC) and 31 (AH) derive from Market 1 model.
PICK_EXCLUDED_MARKET_IDS: tuple[int, ...] = (31,)  # M31 AH: CLV negative OOS, crude M1 derivation

# Leagues excluded from pick generation (still ingested for training data).
# Bundesliga: CLV -0.12% OOS — Pinnacle lines too efficient.
PICK_EXCLUDED_LEAGUE_IDS: tuple[int, ...] = (78,)

# Per-league Kelly reduction factors (sparse CLV or marginal edge).
# PL: CLV +0.08% OOS — barely positive, reduce exposure.
LEAGUE_KELLY_REDUCTION: Dict[int, float] = {
    39: 0.5,  # Premier League: halve Kelly fraction
}

# --- Risk thresholds ---
# Picks with marginal edge (<3%) historically show negative ROI.
DEFAULT_MIN_EDGE: float = 0.03
# Per-market edge overrides (sparse odds data → require higher edge).
MARKET_MIN_EDGE_OVERRIDES: Dict[int, float] = {
    80: 0.05,  # Cards: sparse odds coverage, require 5% edge
}
DEFAULT_MIN_EV: float = 0.02

# CLV auto-disable: reduce Kelly by this factor when a market's avg CLV is below threshold.
CLV_NEGATIVE_THRESHOLD: float = -0.05
CLV_MIN_SAMPLE_SIZE: int = 50
CLV_KELLY_REDUCTION_FACTOR: float = 0.5
# Odds bounds: model calibration degrades at extremes; vig is proportionally
# higher on long-shots.  Keep picks in a sane range.
DEFAULT_MIN_ODDS: float = 1.10
DEFAULT_MAX_ODDS: float = 8.0

# --- Kelly sizing ---
DEFAULT_KELLY_FRACTION: float = 0.125  # Eighth-Kelly (ultra-conservative for initial live betting)
MAX_STAKE_FRACTION: float = 0.03  # Never risk more than 3% of bankroll
DEFAULT_BANKROLL: float = 1000.0


def kelly_fraction(model_prob: float, odds: float, fraction: float = DEFAULT_KELLY_FRACTION) -> float:
    """Compute fractional Kelly stake as fraction of bankroll.

    Full Kelly = (p * b - q) / b  where p = model_prob, q = 1-p, b = odds-1.
    Returns 0.0 for negative or zero Kelly, capped at MAX_STAKE_FRACTION.
    """
    p = max(0.0, min(1.0, float(model_prob)))
    b = float(odds) - 1.0
    if b <= 0:
        return 0.0
    q = 1.0 - p
    full_kelly = (p * b - q) / b
    if full_kelly <= 0:
        return 0.0
    return min(full_kelly * float(fraction), MAX_STAKE_FRACTION)


def _normalized_final_statuses() -> List[str]:
    normalized = {
        str(status).strip().upper()
        for status in FINAL_STATUSES
        if str(status).strip()
    }
    return sorted(normalized)


def _final_statuses_sql_list() -> str:
    statuses = _normalized_final_statuses() or ["FT"]
    return ", ".join("'" + status.replace("'", "''") + "'" for status in statuses)


def is_final_status(status: Optional[str]) -> bool:
    normalized = str(status).strip().upper() if status is not None else ""
    return bool(normalized) and normalized in set(_normalized_final_statuses())


def utc_now_z() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def ensure_fixtures_results_integrity(conn: sqlite3.Connection) -> None:
    final_statuses_sql = _final_statuses_sql_list()
    # Drop + recreate triggers so that FINAL_STATUSES changes take effect
    # on existing databases (CREATE TRIGGER IF NOT EXISTS would keep stale SQL).
    conn.execute("DROP TRIGGER IF EXISTS trg_fixtures_results_goals_null_non_final_ai")
    conn.execute(
        f"""
        CREATE TRIGGER IF NOT EXISTS trg_fixtures_results_goals_null_non_final_ai
        AFTER INSERT ON fixtures_results
        FOR EACH ROW
        WHEN UPPER(COALESCE(NEW.status, '')) NOT IN ({final_statuses_sql})
             AND (NEW.goals_home IS NOT NULL OR NEW.goals_away IS NOT NULL)
        BEGIN
            UPDATE fixtures_results
            SET goals_home = NULL,
                goals_away = NULL
            WHERE fixture_id = NEW.fixture_id;
        END;
        """
    )
    conn.execute("DROP TRIGGER IF EXISTS trg_fixtures_results_goals_null_non_final_au")
    conn.execute(
        f"""
        CREATE TRIGGER IF NOT EXISTS trg_fixtures_results_goals_null_non_final_au
        AFTER UPDATE ON fixtures_results
        FOR EACH ROW
        WHEN UPPER(COALESCE(NEW.status, '')) NOT IN ({final_statuses_sql})
             AND (NEW.goals_home IS NOT NULL OR NEW.goals_away IS NOT NULL)
        BEGIN
            UPDATE fixtures_results
            SET goals_home = NULL,
                goals_away = NULL
            WHERE fixture_id = NEW.fixture_id;
        END;
        """
    )
    conn.execute(
        f"""
        UPDATE fixtures_results
        SET goals_home = NULL,
            goals_away = NULL
        WHERE UPPER(COALESCE(status, '')) NOT IN ({final_statuses_sql})
          AND (goals_home IS NOT NULL OR goals_away IS NOT NULL)
        """
    )


def ensure_paper_bets_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS paper_bets (
            id INTEGER PRIMARY KEY,
            snapshot_date TEXT NOT NULL,
            fixture_id INTEGER NOT NULL,
            market_id INTEGER NOT NULL,
            market_name TEXT NOT NULL,
            selection TEXT NOT NULL,
            bookmaker_exec_id INTEGER NOT NULL,
            bookmaker_exec_name TEXT NOT NULL,
            odd_exec REAL NOT NULL,
            fair_odds REAL,
            edge REAL,
            ev_market REAL,
            kickoff_utc TEXT,
            status_at_pick TEXT,
            picked_at_utc TEXT NOT NULL,
            settled_at_utc TEXT,
            result INTEGER,
            roi REAL,
            note TEXT,
            UNIQUE(snapshot_date, fixture_id, market_id, selection)
        );
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_paper_bets_result ON paper_bets (result);")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_paper_bets_fixture_id ON paper_bets (fixture_id);")
    # Incremental schema migrations (safe for existing databases)
    for col_def in (
        ("stake", "REAL DEFAULT 1.0"),
        ("closing_odds", "REAL"),
        ("clv", "REAL"),
        ("closing_captured_at_utc", "TEXT"),
        ("model_prob", "REAL"),
        ("line", "REAL"),
        ("model_source", "TEXT"),
    ):
        try:
            conn.execute(f"ALTER TABLE paper_bets ADD COLUMN {col_def[0]} {col_def[1]}")
        except sqlite3.OperationalError as e:
            if "duplicate column" in str(e).lower():
                continue  # Column already exists
            raise
    conn.execute("CREATE INDEX IF NOT EXISTS idx_paper_bets_snapshot_date ON paper_bets (snapshot_date);")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_paper_bets_snapshot_result ON paper_bets (snapshot_date, result);")
    conn.commit()


def get_latest_snapshot_date(conn: sqlite3.Connection) -> Optional[str]:
    row = conn.execute("SELECT MAX(snapshot_date) FROM prematch_value_signals").fetchone()
    return row[0] if row and row[0] else None


def _fetch_pick_candidates(
    conn: sqlite3.Connection,
    snapshot_date: str,
    market_id: Optional[int],
    min_edge: float,
    min_ev: float,
    only_complete_baseline: bool,
    include_incomplete: bool,
    limit: int,
    min_odds: float = DEFAULT_MIN_ODDS,
    max_odds: float = DEFAULT_MAX_ODDS,
) -> List[sqlite3.Row]:
    conn.row_factory = sqlite3.Row

    # Introspect table columns once — test tables may omit newer columns.
    cols = {r[1] for r in conn.execute("PRAGMA table_info(prematch_value_signals)").fetchall()}

    where_clauses: List[str] = [
        "snapshot_date = ?",
        "status = ?",
        "odd_exec >= ?",
        "odd_exec <= ?",
    ]
    params: List[Any] = [snapshot_date, "NS", float(min_odds), float(max_odds)]

    excluded_market_ids = tuple(int(market) for market in PICK_EXCLUDED_MARKET_IDS)
    if excluded_market_ids:
        placeholders = ", ".join("?" for _ in excluded_market_ids)
        where_clauses.append(f"market_id NOT IN ({placeholders})")
        params.extend(excluded_market_ids)

    excluded_league_ids = tuple(int(lid) for lid in PICK_EXCLUDED_LEAGUE_IDS)
    if excluded_league_ids and "league_id" in cols:
        placeholders = ", ".join("?" for _ in excluded_league_ids)
        where_clauses.append(f"(league_id IS NULL OR league_id NOT IN ({placeholders}))")
        params.extend(excluded_league_ids)

    if market_id is not None:
        where_clauses.append("market_id = ?")
        params.append(int(market_id))

    if only_complete_baseline:
        where_clauses.append("p_ref_novig IS NOT NULL")
        # Require independent reference bookmaker (block self-referential baselines
        # where bookmaker_ref_id == bookmaker_exec_id and model_prob is used as p_ref).
        if "bookmaker_ref_id" in cols:
            where_clauses.append("bookmaker_ref_id != bookmaker_exec_id")
        # Exclude heuristic-only signals (no ML model behind them).
        if "model_source" in cols:
            where_clauses.append(
                "(model_source IS NULL OR model_source != 'heuristic_fallback')"
            )

    if include_incomplete:
        where_clauses.append("(edge >= ? OR edge IS NULL)")
        params.append(min_edge)
        where_clauses.append("(ev_market >= ? OR ev_market IS NULL)")
        params.append(min_ev)
    else:
        where_clauses.append("edge >= ?")
        params.append(min_edge)
        where_clauses.append("ev_market >= ?")
        params.append(min_ev)

    where_sql = " AND ".join(where_clauses)
    # Build SELECT column list — new columns may not exist in test schemas.
    select_cols = [
        "snapshot_date", "fixture_id", "market_id", "market_name", "selection",
        "bookmaker_exec_id", "bookmaker_exec_name", "odd_exec", "fair_odds",
        "edge", "ev_market", "kickoff_utc", "status", "p_ref_novig", "note",
    ]
    for optional_col in ("model_prob", "line", "model_source"):
        if optional_col in cols:
            select_cols.append(optional_col)
        else:
            select_cols.append(f"NULL AS {optional_col}")
    select_sql = ",\n            ".join(select_cols)
    rows = conn.execute(
        f"""
        SELECT
            {select_sql}
        FROM prematch_value_signals
        WHERE {where_sql}
        ORDER BY
            (ev_market IS NULL) ASC,
            ev_market DESC,
            (edge IS NULL) ASC,
            edge DESC,
            fixture_id ASC
        LIMIT ?
        """,
        [*params, int(limit)],
    ).fetchall()
    return rows


def _build_clv_reduction_map(conn: sqlite3.Connection) -> Dict[int, float]:
    """Query settled CLV per market and return Kelly reduction factors.

    Returns a dict of ``{market_id: factor}`` where ``factor < 1.0`` means
    the market has persistently negative CLV and Kelly stake should be reduced.
    Markets with insufficient data or positive CLV are not included.
    """
    reduction: Dict[int, float] = {}
    try:
        rows = conn.execute(
            """
            SELECT market_id,
                   AVG(clv) AS avg_clv,
                   COUNT(*) AS n
            FROM paper_bets
            WHERE result IS NOT NULL AND clv IS NOT NULL
            GROUP BY market_id
            """,
        ).fetchall()
        for row in rows:
            n = int(row[2] if isinstance(row, (list, tuple)) else row["n"])
            avg_clv = float(row[1] if isinstance(row, (list, tuple)) else row["avg_clv"])
            mid = int(row[0] if isinstance(row, (list, tuple)) else row["market_id"])
            if n >= CLV_MIN_SAMPLE_SIZE and avg_clv < CLV_NEGATIVE_THRESHOLD:
                reduction[mid] = CLV_KELLY_REDUCTION_FACTOR
                logging.warning(
                    "CLV_GUARD market_id=%d avg_clv=%.4f n=%d → Kelly reduced to %.0f%%",
                    mid, avg_clv, n, CLV_KELLY_REDUCTION_FACTOR * 100,
                )
    except Exception:
        logging.debug("CLV guard query failed", exc_info=True)
    return reduction


def pick_paper_bets(
    conn: sqlite3.Connection,
    snapshot_date: str,
    market_id: Optional[int] = None,
    min_edge: float = DEFAULT_MIN_EDGE,
    min_ev: float = DEFAULT_MIN_EV,
    only_complete_baseline: bool = True,
    include_incomplete: bool = False,
    limit: int = 10,
    min_odds: float = DEFAULT_MIN_ODDS,
    max_odds: float = DEFAULT_MAX_ODDS,
    max_bets_per_fixture: int = 1,
) -> Dict[str, int]:
    ensure_paper_bets_schema(conn)

    # CLV guard: reduce Kelly for markets with persistently negative CLV.
    clv_reduction = _build_clv_reduction_map(conn)

    candidates = _fetch_pick_candidates(
        conn=conn,
        snapshot_date=snapshot_date,
        market_id=market_id,
        min_edge=min_edge,
        min_ev=min_ev,
        only_complete_baseline=only_complete_baseline,
        include_incomplete=include_incomplete,
        limit=limit,
        min_odds=float(min_odds),
        max_odds=float(max_odds),
    )

    picked_at = utc_now_z()
    inserted = 0
    skipped_incomplete = 0
    skipped_correlated = 0

    # Deduplicate by (fixture_id, market_id): candidates are sorted by EV DESC,
    # so the first candidate per fixture+market is already the best selection.
    # This allows independent markets (e.g. Match Winner + O/U 2.5) on the same
    # fixture while preventing duplicate selections within a single market.
    fixture_market_bet_counts: Dict[tuple[int, int], int] = {}

    for r in candidates:
        # Min-edge/min-ev filters are numeric. If a candidate has NULL edge/ev,
        # keep it out of picks even when include_incomplete=true.
        if r["edge"] is None or r["ev_market"] is None:
            skipped_incomplete += 1
            continue

        fid = int(r["fixture_id"])
        mid = int(r["market_id"])
        # Per-market min_edge override (e.g., Market 80 requires 5% edge).
        market_min_edge = MARKET_MIN_EDGE_OVERRIDES.get(mid)
        if market_min_edge is not None and float(r["edge"]) < market_min_edge:
            continue
        if max_bets_per_fixture > 0:
            current_count = fixture_market_bet_counts.get((fid, mid), 0)
            if current_count >= max_bets_per_fixture:
                skipped_correlated += 1
                continue

        # Compute Kelly stake using the model's probability estimate.
        # Prefer direct model_prob column; fall back to back-derivation
        # from ev_market: ev = model_prob * odds - 1 ⇒ model_prob = (ev + 1) / odds.
        odd_exec_val = float(r["odd_exec"])
        ev_val = float(r["ev_market"])
        raw_model_prob = r["model_prob"]
        if raw_model_prob is not None:
            model_prob_est = float(raw_model_prob)
        elif odd_exec_val > 0:
            model_prob_est = (ev_val + 1.0) / odd_exec_val
        else:
            model_prob_est = 0.0
        model_prob_est = max(0.0, min(1.0, model_prob_est))
        stake = kelly_fraction(model_prob_est, odd_exec_val)
        # Apply CLV reduction if market has persistently negative CLV.
        clv_factor = clv_reduction.get(mid)
        if clv_factor is not None:
            stake *= clv_factor
        # Apply per-league Kelly reduction (marginal CLV leagues).
        if LEAGUE_KELLY_REDUCTION:
            try:
                lid_row = conn.execute(
                    "SELECT league_id FROM fixtures_results WHERE fixture_id = ?",
                    (fid,),
                ).fetchone()
                if lid_row is not None and lid_row[0] is not None:
                    league_factor = LEAGUE_KELLY_REDUCTION.get(int(lid_row[0]))
                    if league_factor is not None:
                        stake *= league_factor
            except sqlite3.OperationalError:
                pass  # Test DB may lack league_id column

        item_line = r["line"] if r["line"] is not None else None
        item_model_source = r["model_source"] if r["model_source"] else None

        cur = conn.execute(
            """
            INSERT OR IGNORE INTO paper_bets (
                snapshot_date,
                fixture_id,
                market_id,
                market_name,
                selection,
                bookmaker_exec_id,
                bookmaker_exec_name,
                odd_exec,
                fair_odds,
                edge,
                ev_market,
                kickoff_utc,
                status_at_pick,
                picked_at_utc,
                stake,
                note,
                model_prob,
                line,
                model_source
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                r["snapshot_date"],
                int(r["fixture_id"]),
                int(r["market_id"]),
                str(r["market_name"]),
                str(r["selection"]),
                int(r["bookmaker_exec_id"]),
                str(r["bookmaker_exec_name"]),
                float(r["odd_exec"]),
                r["fair_odds"],
                r["edge"],
                r["ev_market"],
                r["kickoff_utc"],
                r["status"],
                picked_at,
                float(stake),
                r["note"],
                model_prob_est,
                float(item_line) if item_line is not None else None,
                item_model_source,
            ),
        )
        actually_inserted = int(cur.rowcount or 0)
        inserted += actually_inserted
        if actually_inserted > 0:
            fixture_market_bet_counts[(fid, mid)] = fixture_market_bet_counts.get((fid, mid), 0) + 1

    skipped_existing = max(0, len(candidates) - skipped_incomplete - skipped_correlated - inserted)

    conn.commit()
    return {
        "candidates_seen": len(candidates),
        "skipped_incomplete": skipped_incomplete,
        "skipped_correlated": skipped_correlated,
        "picked_rows_inserted": inserted,
        "skipped_existing": skipped_existing,
    }


def _parse_ou_selection(selection: str) -> Tuple[Optional[str], Optional[float]]:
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


def _result_for_ou(total: int, direction: str, line: float) -> Optional[int]:
    """Resolve over/under result. Returns None on push (integer line exact match)."""
    # Integer line push: total == line → void.
    if abs(line - round(line)) < 1e-9 and total == int(round(line)):
        return None
    if direction == "over":
        return 1 if total > line else 0
    if direction == "under":
        return 1 if total < line else 0
    return None


_AH_SEL_RE = re.compile(
    r"^(home|away)[\s_]*(cover)?[\s]*([+-]?\d+(?:\.\d+)?)$", re.IGNORECASE
)
_AH_PROVIDER_RE = re.compile(
    r"^(Home|Away)\s+([+-]?\d+(?:\.\d+)?)$", re.IGNORECASE
)


def _parse_ah_settlement_selection(
    selection: str,
) -> Tuple[Optional[str], Optional[float]]:
    """Parse AH selection into (side, line).

    Handles formats: "Home -1.5", "Away +0.5", "home_cover -1.5", "home_cover".
    For "home_cover"/"away_cover" without embedded line, returns None line
    (caller must skip settlement).
    """
    sel = str(selection).strip()
    # Try provider format first: "Home -1.5"
    m = _AH_PROVIDER_RE.match(sel)
    if m:
        side = m.group(1).strip().lower()
        try:
            line = float(m.group(2))
        except ValueError:
            return None, None
        return side, line
    # Try "home_cover -1.5" or "away_cover +0.5"
    m2 = _AH_SEL_RE.match(sel)
    if m2:
        side = m2.group(1).strip().lower()
        try:
            line = float(m2.group(3))
        except ValueError:
            return None, None
        return side, line
    return None, None


def _settle_asian_handicap(
    goals_home: int,
    goals_away: int,
    side: str,
    line: float,
    stake: float,
    odds: float,
) -> Tuple[Optional[int], float]:
    """Settle an Asian Handicap bet.

    Returns ``(result, roi)`` where result is 1 (win), 0 (loss), or None (push/void).
    Quarter lines are split into two adjacent half-lines.
    """
    # Determine if quarter line (e.g. -0.25, -0.75, +1.25).
    remainder = abs(line) % 0.5
    is_quarter = remainder > 0.1 and remainder < 0.4  # ~0.25

    if is_quarter:
        # Split into two half-lines.
        lower = math.floor(line * 2) / 2.0  # e.g. -0.25 → -0.5
        upper = math.ceil(line * 2) / 2.0   # e.g. -0.25 → 0.0
        r1 = _ah_single_line(goals_home, goals_away, side, lower)
        r2 = _ah_single_line(goals_home, goals_away, side, upper)
        # Combine half-results.
        if r1 == 1 and r2 == 1:
            return 1, stake * (odds - 1.0)
        if r1 == 0 and r2 == 0:
            return 0, -stake
        # Half win / half loss / half push combinations.
        roi = 0.0
        for r in (r1, r2):
            if r == 1:
                roi += 0.5 * stake * (odds - 1.0)
            elif r == 0:
                roi -= 0.5 * stake
            # r is None (push) → 0 contribution
        result = 1 if roi > 0 else (0 if roi < 0 else None)
        return result, roi
    else:
        r = _ah_single_line(goals_home, goals_away, side, line)
        if r is None:
            return None, 0.0  # push — stake refunded
        roi = stake * (odds - 1.0) if r == 1 else -stake
        return r, roi


def _ah_single_line(
    goals_home: int, goals_away: int, side: str, line: float
) -> Optional[int]:
    """Settle a single AH line. Returns 1/0/None (push)."""
    if side == "home":
        adjusted = goals_home + line - goals_away
    else:  # away
        adjusted = goals_away + line - goals_home
    if abs(adjusted) < 1e-9:
        return None  # push
    return 1 if adjusted > 0 else 0


def _result_for_market(
    market_id: int,
    selection: str,
    goals_home: Optional[int],
    goals_away: Optional[int],
    *,
    total_corners: Optional[int] = None,
    total_yellow_cards: Optional[int] = None,
) -> Optional[int]:
    if market_id == 1:
        if goals_home is None or goals_away is None:
            return None
        g_home, g_away = int(goals_home), int(goals_away)
        normalized_selection = str(selection).strip().lower()
        if normalized_selection == "home":
            return 1 if g_home > g_away else 0
        if normalized_selection == "draw":
            return 1 if g_home == g_away else 0
        if normalized_selection == "away":
            return 1 if g_away > g_home else 0
        return None

    if market_id == 5:
        if goals_home is None or goals_away is None:
            return None
        total = int(goals_home) + int(goals_away)
        direction, line = _parse_ou_selection(selection)
        if direction is not None and line is not None:
            return _result_for_ou(total, direction, line)
        # Legacy hardcoded fallback for existing bets.
        if selection == "Over 2.5":
            return 1 if total >= 3 else 0
        if selection == "Under 2.5":
            return 1 if total <= 2 else 0
        return None

    if market_id == 10:
        if goals_home is None or goals_away is None:
            return None
        g_home, g_away = int(goals_home), int(goals_away)
        sel = str(selection).strip().lower().replace("/", "_").replace(" ", "_")
        if sel in ("home_draw", "1x", "home_or_draw"):
            return 1 if g_home >= g_away else 0
        if sel in ("home_away", "12", "home_or_away"):
            return 1 if g_home != g_away else 0
        if sel in ("draw_away", "x2", "draw_or_away"):
            return 1 if g_away >= g_home else 0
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
        direction, line = _parse_ou_selection(selection)
        if direction is None or line is None:
            return None
        return _result_for_ou(int(total_corners), direction, line)

    if market_id == 80:
        if total_yellow_cards is None:
            return None
        direction, line = _parse_ou_selection(selection)
        if direction is None or line is None:
            return None
        return _result_for_ou(int(total_yellow_cards), direction, line)

    return None


def settle_pending_bets(conn: sqlite3.Connection) -> int:
    conn.row_factory = sqlite3.Row
    # Ensure fixture_statistics table exists (needed for corners/cards settlement).
    ensure_fixture_statistics_schema(conn)
    # Single JOIN instead of N+1 per-bet fixture lookups
    pending = conn.execute(
        """
        WITH stats_agg AS (
            SELECT fixture_id,
                   CASE WHEN SUM(CASE WHEN corner_kicks IS NOT NULL THEN 1 ELSE 0 END) = 2
                        THEN SUM(corner_kicks) END AS total_corners,
                   CASE WHEN SUM(CASE WHEN yellow_cards IS NOT NULL THEN 1 ELSE 0 END) = 2
                        THEN SUM(yellow_cards) END AS total_yellow_cards
            FROM fixture_statistics
            GROUP BY fixture_id
        )
        SELECT pb.id, pb.fixture_id, pb.market_id, pb.selection, pb.odd_exec, pb.stake,
               fr.status AS fr_status, fr.goals_home, fr.goals_away,
               sa.total_corners,
               sa.total_yellow_cards
        FROM paper_bets pb
        LEFT JOIN fixtures_results fr ON fr.fixture_id = pb.fixture_id
        LEFT JOIN stats_agg sa ON sa.fixture_id = pb.fixture_id
        WHERE pb.result IS NULL
        ORDER BY pb.id ASC
        """
    ).fetchall()

    settled_at = utc_now_z()
    settled = 0

    conn.execute("SAVEPOINT settle_bets")
    try:
        for bet in pending:
            bet_id = int(bet["id"])
            if bet["fr_status"] is None:
                log.debug("settle: skipping bet id=%d — no fixture_results row", bet_id)
                continue
            if not is_final_status(bet["fr_status"]):
                continue

            mid = int(bet["market_id"])
            odd_exec = float(bet["odd_exec"])
            raw_stake = float(bet["stake"]) if bet["stake"] is not None else 0.0
            stake = raw_stake if raw_stake > 0 else 1.0

            # Asian Handicap needs special settlement (quarter-line half-win/loss).
            if mid == 31:
                if bet["goals_home"] is None or bet["goals_away"] is None:
                    log.debug("settle: skipping AH bet id=%d — missing goals", bet_id)
                    continue
                side, ah_line = _parse_ah_settlement_selection(str(bet["selection"]))
                if side is None or ah_line is None:
                    log.debug("settle: skipping AH bet id=%d — unparseable selection '%s'", bet_id, bet["selection"])
                    continue
                result, roi = _settle_asian_handicap(
                    int(bet["goals_home"]),
                    int(bet["goals_away"]),
                    side,
                    ah_line,
                    stake,
                    odd_exec,
                )
                if result is None:
                    log.debug("settle: skipping AH bet id=%d — settlement returned None", bet_id)
                    continue
            else:
                result = _result_for_market(
                    market_id=mid,
                    selection=str(bet["selection"]),
                    goals_home=bet["goals_home"],
                    goals_away=bet["goals_away"],
                    total_corners=bet["total_corners"],
                    total_yellow_cards=bet["total_yellow_cards"],
                )
                if result is None:
                    log.debug(
                        "settle: skipping bet id=%d market=%d — missing data (goals=%s/%s corners=%s cards=%s)",
                        bet_id, mid, bet["goals_home"], bet["goals_away"],
                        bet["total_corners"], bet["total_yellow_cards"],
                    )
                    continue
                roi = stake * (odd_exec - 1.0) if result == 1 else -stake

            conn.execute(
                """
                UPDATE paper_bets
                SET result = ?, roi = ?, settled_at_utc = ?
                WHERE id = ? AND result IS NULL
                """,
                (int(result), float(roi), settled_at, int(bet["id"])),
            )
            if conn.execute("SELECT changes()").fetchone()[0] > 0:
                settled += 1

        conn.execute("RELEASE SAVEPOINT settle_bets")
    except Exception:
        conn.execute("ROLLBACK TO SAVEPOINT settle_bets")
        conn.execute("RELEASE SAVEPOINT settle_bets")
        raise

    conn.commit()
    return settled


def _selection_key_for_paper_bet(market_id: int, selection: str) -> str:
    """Map paper_bets selection labels back to odds_snapshots selection_key."""
    sel = str(selection).strip()
    if market_id == 1:
        return {"Home": "home", "Draw": "draw", "Away": "away"}.get(sel, sel.lower())
    if market_id in (5, 45, 80):
        if sel.startswith("Over"):
            return "over"
        if sel.startswith("Under"):
            return "under"
        return sel.lower()
    if market_id == 8:
        return {"Yes": "yes", "No": "no"}.get(sel, sel.lower())
    if market_id == 10:
        normalized = sel.lower().replace("/", "_").replace(" ", "_")
        return {"home_draw": "home_draw", "home_away": "home_away", "draw_away": "draw_away"}.get(
            normalized, normalized
        )
    if market_id == 31:
        side, _ = _parse_ah_settlement_selection(sel)
        return "home_cover" if side == "home" else "away_cover" if side == "away" else sel.lower()
    return sel.lower()


def _line_for_paper_bet(market_id: int, selection: str):
    """Extract the numeric line from a paper_bet selection string, or None."""
    if market_id in (5, 45, 80):
        _, line = _parse_ou_selection(selection)
        return line
    if market_id == 31:
        _, line = _parse_ah_settlement_selection(selection)
        return line
    return None


def capture_closing_odds(conn: sqlite3.Connection) -> int:
    """Populate closing_odds and CLV for bets that lack them.

    Uses the latest odds_snapshot for the bet's fixture/market/selection/bookmaker
    as the closing line proxy.  Processes both unsettled and already-settled bets
    so that historically settled bets can be backfilled with CLV.
    """
    conn.row_factory = sqlite3.Row

    # Build a mapping from paper_bet selection → odds_snapshots selection_key
    try:
        pending = conn.execute(
            """
            SELECT id, fixture_id, market_id, selection, bookmaker_exec_id, odd_exec
            FROM paper_bets
            WHERE closing_odds IS NULL
            ORDER BY id ASC
            """
        ).fetchall()
    except sqlite3.OperationalError as exc:
        log.warning("capture_closing_odds skipped: %s", exc)
        return 0

    if not pending:
        return 0

    # Pre-compute selection keys and group bets for batch lookup
    bet_data = []
    for bet in pending:
        mid = int(bet["market_id"])
        sel = str(bet["selection"])
        sel_key = _selection_key_for_paper_bet(mid, sel)
        line = _line_for_paper_bet(mid, sel)
        bet_data.append({
            "id": int(bet["id"]),
            "fixture_id": int(bet["fixture_id"]),
            "market_id": mid,
            "selection_key": sel_key,
            "line": line,
            "bookmaker_id": int(bet["bookmaker_exec_id"]),
            "odd_exec": float(bet["odd_exec"]),
        })

    # Batch-fetch latest closing odds for all pending bets in one query
    # using a CTE with ROW_NUMBER to get the latest snapshot per combo
    try:
        # Build a temp table with the lookup keys to join against
        conn.execute("CREATE TEMP TABLE IF NOT EXISTS _clv_lookup (bet_id INTEGER, fixture_id INTEGER, market_id INTEGER, selection_key TEXT, line REAL, bookmaker_id INTEGER)")
        conn.execute("DELETE FROM _clv_lookup")
        conn.executemany(
            "INSERT INTO _clv_lookup VALUES (?, ?, ?, ?, ?, ?)",
            [(b["id"], b["fixture_id"], b["market_id"], b["selection_key"], b["line"], b["bookmaker_id"]) for b in bet_data],
        )

        # Single query: latest snapshot per bet using a correlated subquery.
        # Line filter uses IS for NULL-safe matching (markets without lines).
        closing_rows = conn.execute(
            """
            SELECT lk.bet_id, os.odds, os.captured_at_utc
            FROM _clv_lookup lk
            INNER JOIN odds_snapshots os
                ON os.fixture_id = lk.fixture_id
               AND os.market_id = lk.market_id
               AND os.selection_key = lk.selection_key
               AND os.bookmaker_id = lk.bookmaker_id
               AND (os.line IS lk.line)
               AND os.id = (
                   SELECT os2.id FROM odds_snapshots os2
                   WHERE os2.fixture_id = lk.fixture_id
                     AND os2.market_id = lk.market_id
                     AND os2.selection_key = lk.selection_key
                     AND os2.bookmaker_id = lk.bookmaker_id
                     AND (os2.line IS lk.line)
                   ORDER BY os2.captured_at_utc DESC, os2.id DESC
                   LIMIT 1
               )
            """
        ).fetchall()

        conn.execute("DROP TABLE IF EXISTS _clv_lookup")
    except sqlite3.OperationalError as exc:
        log.warning("capture_closing_odds: odds_snapshots batch query failed: %s", exc)
        try:
            conn.execute("DROP TABLE IF EXISTS _clv_lookup")
        except sqlite3.OperationalError:
            pass
        return 0

    # Index closing results by bet_id for fast lookup
    closing_by_bet = {int(row["bet_id"]): row for row in closing_rows}

    updated = 0
    captured_at = utc_now_z()

    conn.execute("SAVEPOINT capture_clv")
    try:
        for b in bet_data:
            row = closing_by_bet.get(b["id"])
            if row is None or row["odds"] is None:
                continue

            closing = float(row["odds"])
            odd_exec = b["odd_exec"]
            # CLV = ln(closing / pick) — positive means we beat the close
            clv = math.log(closing / odd_exec) if closing > 0 and odd_exec > 0 else 0.0

            conn.execute(
                """
                UPDATE paper_bets
                SET closing_odds = ?, clv = ?, closing_captured_at_utc = ?
                WHERE id = ? AND closing_odds IS NULL
                """,
                (closing, clv, captured_at, b["id"]),
            )
            updated += 1

        conn.execute("RELEASE SAVEPOINT capture_clv")
    except Exception:
        conn.execute("ROLLBACK TO SAVEPOINT capture_clv")
        conn.execute("RELEASE SAVEPOINT capture_clv")
        raise

    conn.commit()
    return updated


def fetch_overall_metrics(conn: sqlite3.Connection) -> Dict[str, float]:
    conn.row_factory = sqlite3.Row
    row = conn.execute(
        """
        SELECT
            COUNT(*) AS total_bets,
            SUM(CASE WHEN result IS NOT NULL THEN 1 ELSE 0 END) AS settled_bets,
            SUM(CASE WHEN result = 1 THEN 1 ELSE 0 END) AS wins,
            SUM(roi) AS roi_sum,
            AVG(roi) AS roi_avg,
            AVG(CASE WHEN result IS NOT NULL THEN CAST(result AS REAL) ELSE NULL END) AS winrate,
            AVG(clv) AS avg_clv,
            SUM(CASE WHEN clv > 0 THEN 1 ELSE 0 END) AS beat_close_count,
            SUM(CASE WHEN clv IS NOT NULL THEN 1 ELSE 0 END) AS clv_count
        FROM paper_bets
        """
    ).fetchone()

    def n(v: Any) -> float:
        return float(v) if v is not None else 0.0

    clv_count = n(row["clv_count"])
    return {
        "total_bets": n(row["total_bets"]),
        "settled_bets": n(row["settled_bets"]),
        "wins": n(row["wins"]),
        "roi_sum": n(row["roi_sum"]),
        "roi_avg": n(row["roi_avg"]),
        "winrate": n(row["winrate"]),
        "avg_clv": n(row["avg_clv"]),
        "beat_close_rate": n(row["beat_close_count"]) / clv_count if clv_count > 0 else 0.0,
    }


def fetch_breakdown(conn: sqlite3.Connection, limit: int = 10) -> List[sqlite3.Row]:
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """
        SELECT
            market_id,
            market_name,
            bookmaker_exec_id,
            bookmaker_exec_name,
            COUNT(*) AS bets,
            SUM(CASE WHEN result IS NOT NULL THEN 1 ELSE 0 END) AS settled,
            SUM(CASE WHEN result = 1 THEN 1 ELSE 0 END) AS wins,
            SUM(roi) AS roi_sum,
            AVG(roi) AS roi_avg,
            AVG(CASE WHEN result IS NOT NULL THEN CAST(result AS REAL) ELSE NULL END) AS winrate
        FROM paper_bets
        GROUP BY market_id, market_name, bookmaker_exec_id, bookmaker_exec_name
        ORDER BY settled DESC, roi_sum DESC, bets DESC
        LIMIT ?
        """,
        (int(limit),),
    ).fetchall()
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=os.getenv("DATABASE_PATH", "database/avenor.db"))
    ap.add_argument("--snapshot-date", default=None)
    ap.add_argument("--market-id", type=int, default=None)
    ap.add_argument("--min-edge", type=float, default=DEFAULT_MIN_EDGE)
    ap.add_argument("--min-ev", type=float, default=DEFAULT_MIN_EV)
    ap.add_argument("--min-odds", type=float, default=DEFAULT_MIN_ODDS)
    ap.add_argument("--max-odds", type=float, default=DEFAULT_MAX_ODDS)
    ap.add_argument("--limit", type=int, default=10)
    ap.add_argument("--only-complete-baseline", action=argparse.BooleanOptionalAction, default=True)
    ap.add_argument("--include-incomplete", action=argparse.BooleanOptionalAction, default=False)
    ap.add_argument("--settle", action=argparse.BooleanOptionalAction, default=True)
    args = ap.parse_args()

    with sqlite3.connect(args.db) as conn:
        ensure_paper_bets_schema(conn)
        snapshot_date = args.snapshot_date or get_latest_snapshot_date(conn)
        if not snapshot_date:
            raise SystemExit("No snapshot_date found in prematch_value_signals.")

        pick_summary = pick_paper_bets(
            conn=conn,
            snapshot_date=snapshot_date,
            market_id=args.market_id,
            min_edge=args.min_edge,
            min_ev=args.min_ev,
            only_complete_baseline=bool(args.only_complete_baseline),
            include_incomplete=bool(args.include_incomplete),
            limit=max(1, int(args.limit)),
            min_odds=args.min_odds,
            max_odds=args.max_odds,
        )

        # Capture closing odds for pending bets before settling
        clv_updated = capture_closing_odds(conn) if args.settle else 0
        settled = settle_pending_bets(conn) if args.settle else 0
        metrics = fetch_overall_metrics(conn)
        breakdown = fetch_breakdown(conn, limit=10)

    print(
        "summary "
        f"snapshot_date={snapshot_date} "
        f"picked_rows_inserted={pick_summary['picked_rows_inserted']} "
        f"pending_settled={settled} "
        f"clv_updated={clv_updated} "
        f"candidates_seen={pick_summary['candidates_seen']} "
        f"skipped_incomplete={pick_summary['skipped_incomplete']} "
        f"skipped_existing={pick_summary['skipped_existing']}"
    )
    print(
        "metrics "
        f"roi_sum={metrics['roi_sum']:.6f} "
        f"roi_avg={metrics['roi_avg']:.6f} "
        f"winrate={metrics['winrate']:.6f} "
        f"avg_clv={metrics['avg_clv']:.6f} "
        f"beat_close_rate={metrics['beat_close_rate']:.4f}"
    )
    print("breakdown_top10")
    for row in breakdown:
        roi_sum = float(row["roi_sum"]) if row["roi_sum"] is not None else 0.0
        roi_avg = float(row["roi_avg"]) if row["roi_avg"] is not None else 0.0
        winrate = float(row["winrate"]) if row["winrate"] is not None else 0.0
        print(
            "breakdown "
            f"market_id={row['market_id']} "
            f"bookmaker_exec_id={row['bookmaker_exec_id']} "
            f"market_name={row['market_name']} "
            f"bookmaker_exec_name={row['bookmaker_exec_name']} "
            f"bets={row['bets']} "
            f"settled={row['settled']} "
            f"wins={row['wins']} "
            f"roi_sum={roi_sum:.6f} "
            f"roi_avg={roi_avg:.6f} "
            f"winrate={winrate:.6f}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
