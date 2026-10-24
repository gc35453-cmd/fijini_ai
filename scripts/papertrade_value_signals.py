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

from backend.config import DATA_SOURCE_MODE
from backend.services.fixture_statistics_service import ensure_fixture_statistics_schema

log = logging.getLogger(__name__)

FINAL_STATUSES: set[str] = {"FT", "AET", "PEN"}
EXECUTION_STATUS_PENDING = "pending_execution"
EXECUTION_STATUS_EXECUTED = "executed"
EXECUTION_STATUS_SKIPPED = "skipped"
# All markets now active for picks. Markets 45 (Corners) and 80 (Cards)
# have dedicated ML models trained on anchor lines (9.5 / 4.5).
# Markets 10 (DC) and 31 (AH) derive from Market 1 model.
PICK_EXCLUDED_MARKET_IDS: tuple[int, ...] = (
    31,  # AH: CLV negative OOS, crude M1 derivation (separate bug, see M31 audit)
    5,   # O/U goals: live settled calibration gap +27pp (model_prob 0.486 vs win_rate 0.216, n=39). Tactical exclusion pending fair_odds audit.
)

# Leagues excluded from pick generation (still ingested for training data).
# Bundesliga: CLV -0.12% OOS — Pinnacle lines too efficient.
PICK_EXCLUDED_LEAGUE_IDS: tuple[int, ...] = (78,)

# When multiple signals exist for the same (fixture, market, selection),
# prefer Betfair Exchange (100) over 1xBet (11) to reduce dependence on
# the less-efficient book.
PICK_BOOKMAKER_PRIORITY: tuple[int, int] = (100, 11)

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
# Per-market minimum odds overrides.  When a market's override is stricter
# than the caller's global min_odds, the override wins.  Applied in SQL
# before LIMIT so the ranking window is not distorted.
MARKET_MIN_ODDS_OVERRIDES: Dict[int, float] = {
    5: 2.00,  # M5 O/U: model catastrophically overconfident on favorites <2.00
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


def kelly_fraction(
    model_prob: float,
    odds: float,
    fraction: float = DEFAULT_KELLY_FRACTION,
    max_stake: float = MAX_STAKE_FRACTION,
) -> float:
    """Compute fractional Kelly stake as fraction of bankroll.

    Full Kelly = (p * b - q) / b  where p = model_prob, q = 1-p, b = odds-1.
    Returns 0.0 for negative or zero Kelly, capped at *max_stake*.
    """
    p = max(0.0, min(1.0, float(model_prob)))
    b = float(odds) - 1.0
    if b <= 0:
        return 0.0
    q = 1.0 - p
    full_kelly = (p * b - q) / b
    if full_kelly <= 0:
        return 0.0
    return min(full_kelly * float(fraction), float(max_stake))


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


def _normalize_execution_status(status: Optional[str]) -> Optional[str]:
    if status is None:
        return None
    normalized = str(status).strip().lower()
    return normalized or None


def _is_confirmed_execution(status: Optional[str]) -> bool:
    normalized = _normalize_execution_status(status)
    return normalized in (None, EXECUTION_STATUS_EXECUTED)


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
        ("stake_eur", "REAL"),
        ("bankroll_at_pick_eur", "REAL"),
        ("roi_eur", "REAL"),
        ("execution_status", f"TEXT DEFAULT '{EXECUTION_STATUS_PENDING}'"),
        ("executed_odds", "REAL"),
        ("settlement_blocked_reason", "TEXT"),
        ("odds_source", "TEXT"),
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


def ensure_bankroll_schema(conn: sqlite3.Connection) -> None:
    """Create bankroll_ledger table and seed initial balance if absent."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS bankroll_ledger (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_type TEXT NOT NULL,
            paper_bet_id INTEGER,
            amount_eur REAL NOT NULL,
            balance_after_eur REAL NOT NULL,
            note TEXT,
            created_at_utc TEXT NOT NULL
        );
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_bankroll_ledger_created ON bankroll_ledger(created_at_utc)"
    )
    # Idempotent init: seed only once
    count = conn.execute(
        "SELECT COUNT(*) FROM bankroll_ledger WHERE event_type = 'init'"
    ).fetchone()[0]
    if count == 0:
        from backend.papertrade_scope import BANKROLL_INITIAL_EUR

        conn.execute(
            "INSERT INTO bankroll_ledger (event_type, paper_bet_id, amount_eur, balance_after_eur, note, created_at_utc) VALUES (?, ?, ?, ?, ?, ?)",
            ("init", None, BANKROLL_INITIAL_EUR, BANKROLL_INITIAL_EUR, "Initial bankroll", utc_now_z()),
        )
    conn.commit()


def get_current_bankroll_eur(conn: sqlite3.Connection) -> float:
    """Return current EUR bankroll balance from the ledger."""
    row = conn.execute(
        "SELECT balance_after_eur FROM bankroll_ledger ORDER BY id DESC LIMIT 1"
    ).fetchone()
    return float(row[0]) if row else 0.0


def is_bankroll_ruined(conn: sqlite3.Connection) -> bool:
    from backend.papertrade_scope import BANKROLL_RUIN_THRESHOLD_EUR

    return get_current_bankroll_eur(conn) < BANKROLL_RUIN_THRESHOLD_EUR


def record_bankroll_event(
    conn: sqlite3.Connection,
    event_type: str,
    paper_bet_id: Optional[int],
    amount_eur: float,
    note: Optional[str] = None,
) -> float:
    """Append ledger entry. Returns new balance. Idempotent for settlement events."""
    if paper_bet_id is not None:
        existing = conn.execute(
            "SELECT 1 FROM bankroll_ledger WHERE event_type = ? AND paper_bet_id = ?",
            (event_type, paper_bet_id),
        ).fetchone()
        if existing:
            return get_current_bankroll_eur(conn)
    current = get_current_bankroll_eur(conn)
    new_balance = max(0.0, current + amount_eur)
    conn.execute(
        "INSERT INTO bankroll_ledger (event_type, paper_bet_id, amount_eur, balance_after_eur, note, created_at_utc) VALUES (?, ?, ?, ?, ?, ?)",
        (event_type, paper_bet_id, amount_eur, new_balance, note, utc_now_z()),
    )
    return new_balance


def adaptive_kelly_params(bankroll_eur: float) -> Tuple[float, float]:
    """Return (kelly_fraction, max_stake_fraction) based on bankroll size."""
    from backend.papertrade_scope import KELLY_TIERS

    for threshold, fraction, max_stake in KELLY_TIERS:
        if bankroll_eur < threshold:
            return fraction, max_stake
    return DEFAULT_KELLY_FRACTION, MAX_STAKE_FRACTION


def is_drawdown_paused(conn: sqlite3.Connection) -> bool:
    """Check if bankroll dropped 30% from peak. Pause starts from the MOST RECENT
    event that first crossed the threshold after a recovery above it."""
    from backend.papertrade_scope import DRAWDOWN_PAUSE_HOURS, DRAWDOWN_PAUSE_THRESHOLD

    peak_row = conn.execute(
        "SELECT MAX(balance_after_eur) FROM bankroll_ledger"
    ).fetchone()
    if not peak_row or peak_row[0] is None:
        return False
    peak = float(peak_row[0])
    current = get_current_bankroll_eur(conn)
    if peak <= 0:
        return False
    drawdown = (peak - current) / peak
    if drawdown < DRAWDOWN_PAUSE_THRESHOLD:
        return False
    threshold_balance = peak * (1.0 - DRAWDOWN_PAUSE_THRESHOLD)
    # Find the latest recovery above threshold (if any), then find the first
    # breach AFTER that recovery. This handles re-breaches correctly.
    last_recovery = conn.execute(
        "SELECT MAX(id) FROM bankroll_ledger WHERE balance_after_eur > ?",
        (threshold_balance,),
    ).fetchone()
    recovery_id = int(last_recovery[0]) if last_recovery and last_recovery[0] is not None else 0
    first_breach_after_recovery = conn.execute(
        "SELECT created_at_utc FROM bankroll_ledger WHERE id > ? AND balance_after_eur <= ? ORDER BY id ASC LIMIT 1",
        (recovery_id, threshold_balance),
    ).fetchone()
    if not first_breach_after_recovery:
        return False
    from datetime import timedelta

    breach_ts = datetime.fromisoformat(first_breach_after_recovery[0].replace("Z", "+00:00"))
    pause_until = breach_ts + timedelta(hours=DRAWDOWN_PAUSE_HOURS)
    return datetime.now(timezone.utc) < pause_until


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

    # Per-market minimum odds: for each overridden market, add a clause that
    # rejects rows below its floor.  Shape: (market_id != X OR odd_exec >= Y)
    # This combines with the global min_odds (already in where_clauses) so
    # both constraints must hold.
    for mkt_id, mkt_min in MARKET_MIN_ODDS_OVERRIDES.items():
        if mkt_min > min_odds:
            where_clauses.append("(market_id != ? OR odd_exec >= ?)")
            params.extend([int(mkt_id), float(mkt_min)])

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
    # Prefer Betfair Exchange (100) > 1xBet (11) > any other — reduces
    # dependence on 1xBet when Betfair has odds for the same selection.
    bookmaker_priority = (
        "CASE bookmaker_exec_id "
        f"WHEN {PICK_BOOKMAKER_PRIORITY[0]} THEN 0 "
        f"WHEN {PICK_BOOKMAKER_PRIORITY[1]} THEN 1 "
        "ELSE 2 END"
    )
    rows = conn.execute(
        f"""
        WITH ranked AS (
            SELECT
                {select_sql},
                ROW_NUMBER() OVER (
                    PARTITION BY snapshot_date, fixture_id, market_id, selection
                    ORDER BY
                        {bookmaker_priority} ASC,
                        (ev_market IS NULL) ASC,
                        ev_market DESC,
                        (edge IS NULL) ASC,
                        edge DESC
                ) AS _rn
            FROM prematch_value_signals
            WHERE {where_sql}
        )
        SELECT * FROM ranked
        WHERE _rn = 1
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
    ensure_bankroll_schema(conn)

    from backend.papertrade_scope import (
        BANKROLL_MIN_BET_EUR,
        DRAWDOWN_PAUSE_HOURS,
        EDGE_MONITOR_CLV_FLOOR,
        EDGE_MONITOR_ELEVATED_MIN_EDGE,
        EDGE_MONITOR_MIN_BETS,
        SMALL_BANKROLL_MARKET_IDS,
        SMALL_BANKROLL_THRESHOLD_EUR,
    )

    # --- Ruin / drawdown guard ---
    if is_bankroll_ruined(conn):
        log.warning("BANKROLL_RUINED: %.2f EUR < threshold", get_current_bankroll_eur(conn))
        return {
            "candidates_seen": 0, "skipped_incomplete": 0, "skipped_correlated": 0,
            "picked_rows_inserted": 0, "skipped_existing": 0,
            "ruin_triggered": True, "drawdown_paused": False, "skipped_min_bet": 0,
        }
    if is_drawdown_paused(conn):
        log.warning("DRAWDOWN_PAUSE: bankroll dropped >30%% from peak, paused for %dh", DRAWDOWN_PAUSE_HOURS)
        return {
            "candidates_seen": 0, "skipped_incomplete": 0, "skipped_correlated": 0,
            "picked_rows_inserted": 0, "skipped_existing": 0,
            "ruin_triggered": False, "drawdown_paused": True, "skipped_min_bet": 0,
        }
    bankroll_eur = get_current_bankroll_eur(conn)

    # --- Edge confidence monitor ---
    rolling_clv_row = conn.execute("""
        SELECT AVG(clv) FROM (
            SELECT clv FROM paper_bets
            WHERE clv IS NOT NULL AND stake_eur IS NOT NULL
            ORDER BY settled_at_utc DESC LIMIT ?
        )
    """, (EDGE_MONITOR_MIN_BETS,)).fetchone()
    count_with_clv = conn.execute(
        "SELECT COUNT(*) FROM paper_bets WHERE clv IS NOT NULL AND stake_eur IS NOT NULL"
    ).fetchone()[0]
    rolling_clv = rolling_clv_row[0] if rolling_clv_row else None
    if count_with_clv >= EDGE_MONITOR_MIN_BETS and rolling_clv is not None and rolling_clv < EDGE_MONITOR_CLV_FLOOR:
        min_edge = max(min_edge, EDGE_MONITOR_ELEVATED_MIN_EDGE)
        log.warning("EDGE_MONITOR: rolling CLV %.4f < floor, raising min_edge to %.0f%%", rolling_clv, min_edge * 100)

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
    inserted_ids: List[int] = []
    skipped_incomplete = 0
    skipped_correlated = 0
    skipped_active_exposure = 0
    skipped_min_bet = 0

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
        # Small bankroll focus: restrict to M1+M5 when < threshold
        if bankroll_eur < SMALL_BANKROLL_THRESHOLD_EUR and mid not in SMALL_BANKROLL_MARKET_IDS:
            continue
        # Adaptive Kelly: more aggressive when small, conservative when large
        kelly_frac, max_stake_frac = adaptive_kelly_params(bankroll_eur)
        stake = kelly_fraction(model_prob_est, odd_exec_val, fraction=kelly_frac, max_stake=max_stake_frac)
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

        # EUR stake from bankroll
        stake_eur = bankroll_eur * stake
        if stake_eur < BANKROLL_MIN_BET_EUR:
            skipped_min_bet += 1
            continue

        # P0: Block duplicate active exposure on same outcome (cross-snapshot)
        _has_active = conn.execute(
            """
            SELECT 1 FROM paper_bets
            WHERE fixture_id = ? AND market_id = ? AND selection = ?
              AND result IS NULL
              AND (execution_status IS NULL OR execution_status != ?)
            LIMIT 1
            """,
            (int(r["fixture_id"]), int(r["market_id"]), str(r["selection"]),
             EXECUTION_STATUS_SKIPPED),
        ).fetchone()
        if _has_active is not None:
            skipped_active_exposure += 1
            continue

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
                model_source,
                stake_eur,
                bankroll_at_pick_eur,
                odds_source
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                float(stake_eur),
                float(bankroll_eur),
                DATA_SOURCE_MODE,
            ),
        )
        actually_inserted = int(cur.rowcount or 0)
        inserted += actually_inserted
        if actually_inserted > 0:
            inserted_ids.append(int(cur.lastrowid))
            fixture_market_bet_counts[(fid, mid)] = fixture_market_bet_counts.get((fid, mid), 0) + 1

    skipped_existing = max(0, len(candidates) - skipped_incomplete - skipped_correlated - skipped_min_bet - skipped_active_exposure - inserted)

    conn.commit()

    # --- Auto-confirm picks (paper trading mode) ---
    auto_confirmed = 0
    if inserted_ids:
        from backend.papertrade_scope import AUTO_CONFIRM_PICKS

        if AUTO_CONFIRM_PICKS:
            placeholders = ", ".join("?" for _ in inserted_ids)
            cur_ac = conn.execute(
                f"""
                UPDATE paper_bets
                SET execution_status = 'executed',
                    executed_odds = odd_exec
                WHERE id IN ({placeholders})
                  AND execution_status = 'pending_execution'
                """,
                inserted_ids,
            )
            auto_confirmed = int(cur_ac.rowcount or 0)
            conn.commit()
            if auto_confirmed > 0:
                log.info("AUTO_CONFIRM: %d picks auto-confirmed (paper trading mode)", auto_confirmed)

    return {
        "candidates_seen": len(candidates),
        "skipped_incomplete": skipped_incomplete,
        "skipped_correlated": skipped_correlated,
        "picked_rows_inserted": inserted,
        "skipped_existing": skipped_existing,
        "skipped_min_bet": skipped_min_bet,
        "skipped_active_exposure": skipped_active_exposure,
        "auto_confirmed": auto_confirmed,
        "ruin_triggered": False,
        "drawdown_paused": False,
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


def _load_pending_bets_for_settlement(conn: sqlite3.Connection) -> List[sqlite3.Row]:
    fixture_results_columns = {
        str(row[1])
        for row in conn.execute("PRAGMA table_info(fixtures_results)").fetchall()
    }
    goals_home_sql = "fr.goals_home" if "goals_home" in fixture_results_columns else "NULL"
    goals_away_sql = "fr.goals_away" if "goals_away" in fixture_results_columns else "NULL"
    return conn.execute(
        f"""
        WITH stats_agg AS (
            SELECT fixture_id,
                   COUNT(*) AS stats_team_rows,
                   SUM(CASE WHEN corner_kicks IS NOT NULL THEN 1 ELSE 0 END) AS corner_team_rows,
                   SUM(CASE WHEN yellow_cards IS NOT NULL THEN 1 ELSE 0 END) AS yellow_card_team_rows,
                   CASE WHEN SUM(CASE WHEN corner_kicks IS NOT NULL THEN 1 ELSE 0 END) = 2
                        THEN SUM(corner_kicks) END AS total_corners,
                   CASE WHEN SUM(CASE WHEN yellow_cards IS NOT NULL THEN 1 ELSE 0 END) = 2
                        THEN SUM(yellow_cards) END AS total_yellow_cards
            FROM fixture_statistics
            GROUP BY fixture_id
        )
        SELECT pb.id, pb.fixture_id, pb.market_id, pb.selection, pb.odd_exec, pb.stake,
               pb.stake_eur, pb.execution_status, pb.executed_odds,
               fr.status AS fr_status, {goals_home_sql} AS goals_home, {goals_away_sql} AS goals_away,
               COALESCE(sa.stats_team_rows, 0) AS stats_team_rows,
               COALESCE(sa.corner_team_rows, 0) AS corner_team_rows,
               COALESCE(sa.yellow_card_team_rows, 0) AS yellow_card_team_rows,
               sa.total_corners,
               sa.total_yellow_cards
        FROM paper_bets pb
        LEFT JOIN fixtures_results fr ON fr.fixture_id = pb.fixture_id
        LEFT JOIN stats_agg sa ON sa.fixture_id = pb.fixture_id
        WHERE pb.result IS NULL
        ORDER BY pb.id ASC
        """
    ).fetchall()


def _join_blocked_reasons(reasons: List[str]) -> Optional[str]:
    normalized = [str(reason).strip() for reason in reasons if str(reason).strip()]
    if not normalized:
        return None
    return ";".join(normalized)


def _update_settlement_blocked_reason(
    conn: sqlite3.Connection,
    bet_id: int,
    blocked_reason: Optional[str],
) -> None:
    conn.execute(
        """
        UPDATE paper_bets
        SET settlement_blocked_reason = ?
        WHERE id = ? AND result IS NULL
        """,
        (blocked_reason, int(bet_id)),
    )


def _settlement_blocked_reasons(bet: sqlite3.Row) -> List[str]:
    reasons: List[str] = []
    exec_status = _normalize_execution_status(bet["execution_status"])
    # Legacy bets (pre-bankroll, stake_eur=NULL) predate the execution confirmation
    # flow — treat pending_execution as settleable (same as NULL/executed).
    is_legacy = bet["stake_eur"] is None
    if exec_status == EXECUTION_STATUS_PENDING and not is_legacy:
        reasons.append("execution_pending_confirmation")
    elif exec_status not in (None, EXECUTION_STATUS_EXECUTED, EXECUTION_STATUS_PENDING):
        # Legacy pending_execution bets (is_legacy=True) are allowed through the
        # first branch; non-legacy pending bets are blocked above.  Only truly
        # unknown statuses (e.g. a typo) should reach this fallback.
        reasons.append(f"unsupported_execution_status:{exec_status}")

    fr_status = bet["fr_status"]
    if fr_status is None:
        reasons.append("missing_fixture_results")
        return reasons
    if not is_final_status(fr_status):
        reasons.append(f"fixture_not_final:{str(fr_status).strip().upper()}")
        return reasons

    market_id = int(bet["market_id"])
    selection = str(bet["selection"])
    goals_missing = bet["goals_home"] is None or bet["goals_away"] is None

    if market_id in (1, 5, 8, 10, 31) and goals_missing:
        reasons.append("missing_goals")
    if market_id == 45 and bet["total_corners"] is None:
        reasons.append("missing_corners_stats")
    if market_id == 80 and bet["total_yellow_cards"] is None:
        reasons.append("missing_cards_stats")

    if market_id in (5, 45, 80):
        direction, line = _parse_ou_selection(selection)
        if direction is None or line is None:
            reasons.append("unparseable_selection")
    elif market_id == 1:
        if selection.strip().lower() not in {"home", "draw", "away"}:
            reasons.append("unparseable_selection")
    elif market_id == 8:
        if selection not in {"Yes", "No"}:
            reasons.append("unparseable_selection")
    elif market_id == 10:
        normalized_selection = selection.strip().lower().replace("/", "_").replace(" ", "_")
        if normalized_selection not in {"home_draw", "1x", "home_or_draw", "home_away", "12", "home_or_away", "draw_away", "x2", "draw_or_away"}:
            reasons.append("unparseable_selection")
    elif market_id == 31:
        side, ah_line = _parse_ah_settlement_selection(selection)
        if side is None or ah_line is None:
            reasons.append("unparseable_selection")

    return reasons


def list_pending_stats_recovery_candidates(conn: sqlite3.Connection) -> List[Dict[str, Any]]:
    prev_factory = conn.row_factory
    conn.row_factory = sqlite3.Row
    try:
        ensure_fixture_statistics_schema(conn)
        ensure_paper_bets_schema(conn)
        pending = _load_pending_bets_for_settlement(conn)
    finally:
        conn.row_factory = prev_factory

    candidates: List[Dict[str, Any]] = []
    for bet in pending:
        fr_status = bet["fr_status"]
        if fr_status is None or not is_final_status(fr_status):
            continue

        market_id = int(bet["market_id"])
        reasons: List[str] = []
        if market_id == 45 and bet["total_corners"] is None:
            reasons.append("missing_corners_stats")
        if market_id == 80 and bet["total_yellow_cards"] is None:
            reasons.append("missing_cards_stats")
        if not reasons:
            continue

        candidates.append(
            {
                "bet_id": int(bet["id"]),
                "fixture_id": int(bet["fixture_id"]),
                "market_id": market_id,
                "selection": str(bet["selection"]),
                "execution_status": _normalize_execution_status(bet["execution_status"]),
                "fixture_status": str(fr_status).strip().upper(),
                "blocked_reasons": reasons,
                "stats_team_rows": int(bet["stats_team_rows"] or 0),
                "corner_team_rows": int(bet["corner_team_rows"] or 0),
                "yellow_card_team_rows": int(bet["yellow_card_team_rows"] or 0),
            }
        )
    return candidates


def get_fixture_ids_requiring_statistics_recovery(
    conn: sqlite3.Connection,
    limit: Optional[int] = None,
) -> List[int]:
    seen: set[int] = set()
    fixture_ids: List[int] = []
    for candidate in list_pending_stats_recovery_candidates(conn):
        fixture_id = int(candidate["fixture_id"])
        if fixture_id in seen:
            continue
        seen.add(fixture_id)
        fixture_ids.append(fixture_id)
        if limit is not None and len(fixture_ids) >= int(limit):
            break
    return fixture_ids


def settle_pending_bets(conn: sqlite3.Connection) -> int:
    conn.row_factory = sqlite3.Row
    # Ensure fixture_statistics table exists (needed for corners/cards settlement).
    ensure_fixture_statistics_schema(conn)
    ensure_bankroll_schema(conn)
    pending = _load_pending_bets_for_settlement(conn)

    settled_at = utc_now_z()
    settled = 0

    conn.execute("SAVEPOINT settle_bets")
    try:
        for bet in pending:
            bet_id = int(bet["id"])

            # Execution guard: only confirmed/legacy bets represent real execution.
            exec_status = _normalize_execution_status(bet["execution_status"])
            if exec_status == EXECUTION_STATUS_SKIPPED:
                conn.execute(
                    "UPDATE paper_bets SET result = 0, roi = 0.0, roi_eur = 0.0, settled_at_utc = ?, settlement_blocked_reason = NULL WHERE id = ? AND result IS NULL",
                    (settled_at, bet_id),
                )
                if conn.execute("SELECT changes()").fetchone()[0] > 0:
                    settled += 1
                continue
            blocked_reasons = _settlement_blocked_reasons(bet)
            blocked_reason = _join_blocked_reasons(blocked_reasons)
            if blocked_reason is not None:
                _update_settlement_blocked_reason(conn, bet_id, blocked_reason)
                log.debug("settle: leaving bet id=%d unresolved — %s", bet_id, blocked_reason)
                continue
            # Legacy bets (NULL) and explicit 'executed' bets generate ledger entries.
            generates_ledger = True

            mid = int(bet["market_id"])
            odd_exec = float(bet["odd_exec"])
            # Only confirmed/legacy bets may consume explicit executed odds.
            executed_odds_val = bet["executed_odds"]
            if executed_odds_val is not None:
                odd_exec = float(executed_odds_val)
            raw_stake = float(bet["stake"]) if bet["stake"] is not None else 0.0
            stake = raw_stake if raw_stake > 0 else 1.0

            # EUR stake for bankroll ledger
            raw_stake_eur = bet["stake_eur"]
            stake_eur_val = float(raw_stake_eur) if raw_stake_eur is not None else None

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
                    # Push (void) — settle as 0 with no bankroll impact.
                    result = 0
                    roi = 0.0
                    log.debug("settle: AH push bet id=%d — settling as void (result=0, roi=0)", bet_id)
                # EUR compounding for AH (proportional scaling)
                roi_eur = None
                if generates_ledger and stake_eur_val is not None and stake_eur_val > 0 and stake > 0:
                    roi_eur = (roi / stake) * stake_eur_val
                    if roi_eur > 0:
                        record_bankroll_event(conn, "settle_win", bet_id, roi_eur)
                    elif roi_eur < 0:
                        record_bankroll_event(conn, "settle_loss", bet_id, roi_eur)
                    else:
                        record_bankroll_event(conn, "settle_push", bet_id, 0.0)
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
                    # Check if this is an O/U push (integer line exact match) vs missing data.
                    goals_missing = bet["goals_home"] is None or bet["goals_away"] is None
                    corners_missing = mid == 45 and bet["total_corners"] is None
                    cards_missing = mid == 80 and bet["total_yellow_cards"] is None
                    if goals_missing or corners_missing or cards_missing:
                        log.debug(
                            "settle: skipping bet id=%d market=%d — missing data (goals=%s/%s corners=%s cards=%s)",
                            bet_id, mid, bet["goals_home"], bet["goals_away"],
                            bet["total_corners"], bet["total_yellow_cards"],
                        )
                        continue
                    # O/U push (void) — settle as 0 with no bankroll impact.
                    result = 0
                    roi = 0.0
                    roi_eur = None
                    if generates_ledger and stake_eur_val is not None and stake_eur_val > 0:
                        record_bankroll_event(conn, "settle_push", bet_id, 0.0)
                        roi_eur = 0.0
                    log.debug("settle: O/U push bet id=%d market=%d — settling as void (result=0, roi=0)", bet_id, mid)
                else:
                    roi = stake * (odd_exec - 1.0) if result == 1 else -stake
                    # EUR compounding for non-AH bets
                    roi_eur = None
                    if generates_ledger and stake_eur_val is not None and stake_eur_val > 0:
                        roi_eur = stake_eur_val * (odd_exec - 1.0) if result == 1 else -stake_eur_val
                        record_bankroll_event(
                            conn,
                            "settle_win" if result == 1 else "settle_loss",
                            bet_id,
                            roi_eur,
                        )

            conn.execute(
                """
                UPDATE paper_bets
                SET result = ?, roi = ?, roi_eur = ?, settled_at_utc = ?, settlement_blocked_reason = NULL
                WHERE id = ? AND result IS NULL
                """,
                (int(result), float(roi), roi_eur, settled_at, int(bet["id"])),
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

    # Detect odds_source column availability (absent in legacy test schemas)
    _pb_cols = {r[1] for r in conn.execute("PRAGMA table_info(paper_bets)").fetchall()}
    _has_odds_source = "odds_source" in _pb_cols
    _source_col = "odds_source" if _has_odds_source else f"'{DATA_SOURCE_MODE}' AS odds_source"

    try:
        pending = conn.execute(
            f"""
            SELECT id, fixture_id, market_id, selection, bookmaker_exec_id, odd_exec,
                   {_source_col}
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
        # P1: resolve odds source — legacy bets (NULL) fall back to current mode
        raw_source = bet["odds_source"]
        odds_source = raw_source if raw_source else DATA_SOURCE_MODE
        bet_data.append({
            "id": int(bet["id"]),
            "fixture_id": int(bet["fixture_id"]),
            "market_id": mid,
            "selection_key": sel_key,
            "line": line,
            "bookmaker_id": int(bet["bookmaker_exec_id"]),
            "odd_exec": float(bet["odd_exec"]),
            "odds_source": odds_source,
        })

    # Batch-fetch latest closing odds for all pending bets in one query
    # using a CTE with ROW_NUMBER to get the latest snapshot per combo
    try:
        # Build a temp table with the lookup keys to join against
        conn.execute("CREATE TEMP TABLE IF NOT EXISTS _clv_lookup (bet_id INTEGER, fixture_id INTEGER, market_id INTEGER, selection_key TEXT, line REAL, bookmaker_id INTEGER, odds_source TEXT)")
        conn.execute("DELETE FROM _clv_lookup")
        conn.executemany(
            "INSERT INTO _clv_lookup VALUES (?, ?, ?, ?, ?, ?, ?)",
            [(b["id"], b["fixture_id"], b["market_id"], b["selection_key"], b["line"], b["bookmaker_id"], b["odds_source"]) for b in bet_data],
        )

        # Single query: latest snapshot per bet using a correlated subquery.
        # Line filter uses IS for NULL-safe matching (markets without lines).
        # P1: source filter prevents cross-source CLV contamination.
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
               AND os.source = lk.odds_source
               AND os.id = (
                   SELECT os2.id FROM odds_snapshots os2
                   WHERE os2.fixture_id = lk.fixture_id
                     AND os2.market_id = lk.market_id
                     AND os2.selection_key = lk.selection_key
                     AND os2.bookmaker_id = lk.bookmaker_id
                     AND (os2.line IS lk.line)
                     AND os2.source = lk.odds_source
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
            # CLV = ln(pick / closing) — positive means we beat the close
            clv = math.log(odd_exec / closing) if closing > 0 and odd_exec > 0 else 0.0

            conn.execute(
                """
                UPDATE paper_bets
                SET closing_odds = ?, clv = ?, closing_captured_at_utc = ?
                WHERE id = ? AND closing_odds IS NULL
                """,
                (closing, clv, captured_at, b["id"]),
            )
            if conn.execute("SELECT changes()").fetchone()[0] > 0:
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
