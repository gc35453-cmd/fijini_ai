#!/usr/bin/env python3
"""
Paper trading loop for Bundesliga prematch value signals.

Flow:
1) Pick candidates from prematch_value_signals (status=NS) into paper_bets.
2) Settle pending paper bets once fixtures_results reaches status=FT.
3) Print ROI summary and market/bookmaker breakdown.
"""

from __future__ import annotations

import argparse
import os
import sqlite3
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional

FINAL_STATUSES: set[str] = {"FT"}
# Stage-B safety switch: corners (45) stays computed in prematch_value_signals
# but is excluded from pick candidates until dedicated baseline support lands.
PICK_EXCLUDED_MARKET_IDS: tuple[int, ...] = (45,)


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
    conn.execute("CREATE INDEX IF NOT EXISTS idx_paper_bets_snapshot_date ON paper_bets (snapshot_date);")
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
) -> List[sqlite3.Row]:
    conn.row_factory = sqlite3.Row

    where_clauses: List[str] = [
        "snapshot_date = ?",
        "status = ?",
    ]
    params: List[Any] = [snapshot_date, "NS"]

    excluded_market_ids = tuple(int(market) for market in PICK_EXCLUDED_MARKET_IDS)
    if excluded_market_ids:
        placeholders = ", ".join("?" for _ in excluded_market_ids)
        where_clauses.append(f"market_id NOT IN ({placeholders})")
        params.extend(excluded_market_ids)

    if market_id is not None:
        where_clauses.append("market_id = ?")
        params.append(int(market_id))

    if only_complete_baseline:
        where_clauses.append("p_ref_novig IS NOT NULL")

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
    rows = conn.execute(
        f"""
        SELECT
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
            status,
            p_ref_novig,
            note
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


def pick_paper_bets(
    conn: sqlite3.Connection,
    snapshot_date: str,
    market_id: Optional[int] = None,
    min_edge: float = 0.0,
    min_ev: float = 0.0,
    only_complete_baseline: bool = True,
    include_incomplete: bool = False,
    limit: int = 10,
) -> Dict[str, int]:
    ensure_paper_bets_schema(conn)
    candidates = _fetch_pick_candidates(
        conn=conn,
        snapshot_date=snapshot_date,
        market_id=market_id,
        min_edge=min_edge,
        min_ev=min_ev,
        only_complete_baseline=only_complete_baseline,
        include_incomplete=include_incomplete,
        limit=limit,
    )

    picked_at = utc_now_z()
    inserted = 0
    skipped_incomplete = 0

    for r in candidates:
        # Min-edge/min-ev filters are numeric. If a candidate has NULL edge/ev,
        # keep it out of picks even when include_incomplete=true.
        if r["edge"] is None or r["ev_market"] is None:
            skipped_incomplete += 1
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
                note
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                r["note"],
            ),
        )
        inserted += int(cur.rowcount or 0)

    skipped_existing = max(0, len(candidates) - skipped_incomplete - inserted)

    conn.commit()
    return {
        "candidates_seen": len(candidates),
        "skipped_incomplete": skipped_incomplete,
        "picked_rows_inserted": inserted,
        "skipped_existing": skipped_existing,
    }


def _result_for_market(
    market_id: int,
    selection: str,
    goals_home: Optional[int],
    goals_away: Optional[int],
) -> Optional[int]:
    if goals_home is None or goals_away is None:
        return None

    g_home = int(goals_home)
    g_away = int(goals_away)
    total = g_home + g_away

    if market_id == 1:
        normalized_selection = str(selection).strip().lower()
        if normalized_selection == "home":
            return 1 if g_home > g_away else 0
        if normalized_selection == "draw":
            return 1 if g_home == g_away else 0
        if normalized_selection == "away":
            return 1 if g_away > g_home else 0
        return None

    if market_id == 5:
        if selection == "Over 2.5":
            return 1 if total >= 3 else 0
        if selection == "Under 2.5":
            return 1 if total <= 2 else 0
        return None

    if market_id == 8:
        btts = g_home > 0 and g_away > 0
        if selection == "Yes":
            return 1 if btts else 0
        if selection == "No":
            return 1 if not btts else 0
        return None

    return None


def settle_pending_bets(conn: sqlite3.Connection) -> int:
    conn.row_factory = sqlite3.Row
    pending = conn.execute(
        """
        SELECT id, fixture_id, market_id, selection, odd_exec
        FROM paper_bets
        WHERE result IS NULL
        ORDER BY id ASC
        """
    ).fetchall()

    settled_at = utc_now_z()
    settled = 0

    for bet in pending:
        fixture = conn.execute(
            """
            SELECT status, goals_home, goals_away
            FROM fixtures_results
            WHERE fixture_id = ?
            """,
            (int(bet["fixture_id"]),),
        ).fetchone()
        if fixture is None:
            continue
        if fixture["status"] != "FT":
            continue

        result = _result_for_market(
            market_id=int(bet["market_id"]),
            selection=str(bet["selection"]),
            goals_home=fixture["goals_home"],
            goals_away=fixture["goals_away"],
        )
        if result is None:
            continue

        odd_exec = float(bet["odd_exec"])
        roi = (odd_exec - 1.0) if result == 1 else -1.0

        conn.execute(
            """
            UPDATE paper_bets
            SET result = ?, roi = ?, settled_at_utc = ?
            WHERE id = ?
            """,
            (int(result), float(roi), settled_at, int(bet["id"])),
        )
        settled += 1

    conn.commit()
    return settled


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
            AVG(CASE WHEN result IS NOT NULL THEN CAST(result AS REAL) ELSE NULL END) AS winrate
        FROM paper_bets
        """
    ).fetchone()

    def n(v: Any) -> float:
        return float(v) if v is not None else 0.0

    return {
        "total_bets": n(row["total_bets"]),
        "settled_bets": n(row["settled_bets"]),
        "wins": n(row["wins"]),
        "roi_sum": n(row["roi_sum"]),
        "roi_avg": n(row["roi_avg"]),
        "winrate": n(row["winrate"]),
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
    ap.add_argument("--db", default=os.getenv("DATABASE_PATH", "database/fijini.db"))
    ap.add_argument("--snapshot-date", default=None)
    ap.add_argument("--market-id", type=int, default=None)
    ap.add_argument("--min-edge", type=float, default=0.0)
    ap.add_argument("--min-ev", type=float, default=0.0)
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
        )

        settled = settle_pending_bets(conn) if args.settle else 0
        metrics = fetch_overall_metrics(conn)
        breakdown = fetch_breakdown(conn, limit=10)

    print(
        "summary "
        f"snapshot_date={snapshot_date} "
        f"picked_rows_inserted={pick_summary['picked_rows_inserted']} "
        f"pending_settled={settled} "
        f"candidates_seen={pick_summary['candidates_seen']} "
        f"skipped_incomplete={pick_summary['skipped_incomplete']} "
        f"skipped_existing={pick_summary['skipped_existing']}"
    )
    print(
        "metrics "
        f"roi_sum={metrics['roi_sum']:.6f} "
        f"roi_avg={metrics['roi_avg']:.6f} "
        f"winrate={metrics['winrate']:.6f}"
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
