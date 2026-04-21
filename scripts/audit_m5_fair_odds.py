#!/usr/bin/env python3
"""
Read-only audit focused on market_id=5 (Goals Over/Under) fair_odds and
settled performance. Produces evidence about:

  1. Signal distribution by line (1.5, 2.5, 3.5, ...)
  2. Reference-bookmaker composition:
        - bookmaker_ref_id == bookmaker_exec_id (self-ref)
        - bookmaker_ref_id != bookmaker_exec_id
        - bookmaker_ref_id == 4 (Pinnacle) specifically
  3. Model source breakdown:
        - stage-b+ref
        - stage-b
        - heuristic_fallback
        - model (calibrated)
  4. Top outliers by edge
  5. Picked vs not-picked (all-time and since cleanup cutoff)
  6. Settled M5 stats: count, win-rate, avg CLV, avg model_prob, gap
  7. Cross-tab: high-edge concentration by line / ref / model_source

Read-only: performs no writes.

Usage:
    .venv/bin/python scripts/audit_m5_fair_odds.py [--db PATH] [--edge-threshold 0.25] [--top-n 20]
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path
from typing import Iterable, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = ROOT / "database" / "avenor.db"

SECTION = "=" * 72


def _hdr(title: str) -> None:
    print("\n" + SECTION)
    print(title)
    print(SECTION)


def _rows(conn: sqlite3.Connection, sql: str, params: Sequence = ()) -> List[tuple]:
    return conn.execute(sql, params).fetchall()


def _table(rows: Iterable[tuple], headers: Sequence[str]) -> None:
    rows = list(rows)
    if not rows:
        print("  (no rows)")
        return
    widths = [max(len(str(h)), max((len(str(r[i])) for r in rows), default=0)) for i, h in enumerate(headers)]
    line = "  " + "  ".join(str(h).ljust(widths[i]) for i, h in enumerate(headers))
    print(line)
    print("  " + "  ".join("-" * w for w in widths))
    for r in rows:
        print("  " + "  ".join(str(r[i]).ljust(widths[i]) for i in range(len(headers))))


def section_signals_by_line(conn: sqlite3.Connection) -> None:
    _hdr("1) M5 signals by line (all snapshots)")
    rows = _rows(
        conn,
        """
        SELECT
            COALESCE(line, -1) AS line,
            COUNT(*) AS n,
            ROUND(AVG(odd_exec), 3) AS avg_odd_exec,
            ROUND(AVG(fair_odds), 3) AS avg_fair_odds,
            ROUND(AVG(edge), 4) AS avg_edge,
            ROUND(MAX(edge), 4) AS max_edge,
            SUM(CASE WHEN p_ref_novig IS NOT NULL THEN 1 ELSE 0 END) AS with_p_ref,
            COUNT(DISTINCT snapshot_date) AS snapshots
        FROM prematch_value_signals
        WHERE market_id = 5
        GROUP BY COALESCE(line, -1)
        ORDER BY line
        """,
    )
    _table(rows, ["line", "n", "avg_odd_exec", "avg_fair", "avg_edge", "max_edge", "with_p_ref", "snapshots"])


def section_ref_vs_exec(conn: sqlite3.Connection) -> None:
    _hdr("2) Reference vs execution bookmaker composition (M5)")
    total = _rows(conn, "SELECT COUNT(*) FROM prematch_value_signals WHERE market_id = 5")[0][0]
    print(f"  total M5 signals: {total}")
    rows = _rows(
        conn,
        """
        SELECT
            bookmaker_ref_id,
            bookmaker_ref_name,
            bookmaker_exec_id,
            bookmaker_exec_name,
            COUNT(*) AS n,
            SUM(CASE WHEN bookmaker_ref_id = bookmaker_exec_id THEN 1 ELSE 0 END) AS self_ref,
            ROUND(AVG(edge), 4) AS avg_edge,
            ROUND(MAX(edge), 4) AS max_edge
        FROM prematch_value_signals
        WHERE market_id = 5
        GROUP BY bookmaker_ref_id, bookmaker_exec_id
        ORDER BY n DESC
        """,
    )
    _table(rows, ["ref_id", "ref_name", "exec_id", "exec_name", "n", "self_ref", "avg_edge", "max_edge"])

    same = _rows(conn, "SELECT COUNT(*) FROM prematch_value_signals WHERE market_id=5 AND bookmaker_ref_id = bookmaker_exec_id")[0][0]
    diff = _rows(conn, "SELECT COUNT(*) FROM prematch_value_signals WHERE market_id=5 AND bookmaker_ref_id != bookmaker_exec_id")[0][0]
    pinnacle = _rows(conn, "SELECT COUNT(*) FROM prematch_value_signals WHERE market_id=5 AND bookmaker_ref_id = 4")[0][0]
    print(f"\n  aggregate: self_ref={same}  cross_ref={diff}  pinnacle_ref(4)={pinnacle}  total={total}")


def section_model_source(conn: sqlite3.Connection) -> None:
    _hdr("3) model_source breakdown (M5)")
    rows = _rows(
        conn,
        """
        SELECT
            COALESCE(model_source, '(null)') AS src,
            CASE
              WHEN COALESCE(note,'') LIKE 'stage-b+ref%recommend%' THEN 'stage-b+ref | recommend'
              WHEN COALESCE(note,'') LIKE 'stage-b+ref%reject%'    THEN 'stage-b+ref | reject'
              WHEN COALESCE(note,'') LIKE 'stage-b+ref%'           THEN 'stage-b+ref | other'
              WHEN COALESCE(note,'') LIKE 'stage-b%recommend%'     THEN 'stage-b | recommend'
              WHEN COALESCE(note,'') LIKE 'stage-b%reject%'        THEN 'stage-b | reject'
              WHEN COALESCE(note,'') LIKE 'stage-b%'               THEN 'stage-b | other'
              WHEN COALESCE(note,'') LIKE '%heuristic%'            THEN 'heuristic'
              WHEN COALESCE(note,'') = ''                          THEN '(empty note)'
              ELSE 'other'
            END AS note_class,
            COUNT(*) AS n,
            ROUND(AVG(edge), 4) AS avg_edge,
            ROUND(MAX(edge), 4) AS max_edge,
            ROUND(AVG(fair_odds), 3) AS avg_fair,
            ROUND(AVG(odd_exec), 3) AS avg_exec,
            SUM(CASE WHEN p_ref_novig IS NOT NULL THEN 1 ELSE 0 END) AS with_p_ref
        FROM prematch_value_signals
        WHERE market_id = 5
        GROUP BY src, note_class
        ORDER BY n DESC
        """,
    )
    _table(rows, ["model_source", "note_class", "n", "avg_edge", "max_edge", "avg_fair", "avg_exec", "with_p_ref"])


def section_top_outliers(conn: sqlite3.Connection, top_n: int) -> None:
    _hdr(f"4) Top {top_n} M5 outliers by edge (signals)")
    rows = _rows(
        conn,
        """
        SELECT
            id, snapshot_date, fixture_id, COALESCE(line,-1) AS line, selection,
            ROUND(odd_exec,3) AS exec, ROUND(fair_odds,3) AS fair,
            ROUND(edge,4) AS edge,
            bookmaker_ref_id AS ref_id, bookmaker_exec_id AS exec_id,
            COALESCE(model_source,'') AS src, COALESCE(note,'') AS note
        FROM prematch_value_signals
        WHERE market_id = 5 AND edge IS NOT NULL
        ORDER BY edge DESC
        LIMIT ?
        """,
        (top_n,),
    )
    _table(rows, ["id", "date", "fx", "line", "sel", "exec", "fair", "edge", "ref_id", "exec_id", "src", "note"])


def section_picked_vs_not(conn: sqlite3.Connection) -> None:
    _hdr("5) M5 picked vs not-picked (lifetime)")
    signals_total = _rows(conn, "SELECT COUNT(*) FROM prematch_value_signals WHERE market_id = 5")[0][0]
    picked_total = _rows(conn, "SELECT COUNT(*) FROM paper_bets WHERE market_id = 5")[0][0]
    picked_open = _rows(conn, "SELECT COUNT(*) FROM paper_bets WHERE market_id = 5 AND result IS NULL")[0][0]
    picked_settled = _rows(conn, "SELECT COUNT(*) FROM paper_bets WHERE market_id = 5 AND result IS NOT NULL")[0][0]
    picked_skipped = _rows(
        conn,
        "SELECT COUNT(*) FROM paper_bets WHERE market_id = 5 AND COALESCE(execution_status,'') = 'skipped'",
    )[0][0]
    print(f"  signals total:       {signals_total}")
    print(f"  paper_bets (all):    {picked_total}")
    print(f"    open:              {picked_open}")
    print(f"    settled:           {picked_settled}")
    print(f"    skipped:           {picked_skipped}")

    rows = _rows(
        conn,
        """
        SELECT
            COALESCE(s.line,-1) AS line_val,
            COUNT(*) AS signals,
            SUM(CASE WHEN pb.id IS NOT NULL THEN 1 ELSE 0 END) AS picked
        FROM prematch_value_signals s
        LEFT JOIN paper_bets pb
          ON pb.snapshot_date = s.snapshot_date
         AND pb.fixture_id = s.fixture_id
         AND pb.market_id = s.market_id
         AND pb.selection = s.selection
        WHERE s.market_id = 5
        GROUP BY COALESCE(s.line,-1)
        ORDER BY line_val
        """,
    )
    print()
    _table(rows, ["line", "signals", "picked"])


def section_settled_stats(conn: sqlite3.Connection) -> None:
    _hdr("6) Settled M5 live-history stats")
    rows = _rows(
        conn,
        """
        SELECT
            COUNT(*) AS n,
            ROUND(AVG(CASE WHEN result = 1 THEN 1.0 ELSE 0.0 END), 4) AS win_rate,
            ROUND(AVG(model_prob), 4) AS avg_model_prob,
            ROUND(AVG(clv), 4) AS avg_clv,
            ROUND(AVG(roi), 4) AS avg_roi,
            SUM(CASE WHEN clv IS NOT NULL THEN 1 ELSE 0 END) AS with_clv,
            SUM(CASE WHEN clv > 0 THEN 1 ELSE 0 END) AS clv_positive
        FROM paper_bets
        WHERE market_id = 5 AND result IS NOT NULL
        """,
    )
    _table(rows, ["n", "win_rate", "avg_model_prob", "avg_clv", "avg_roi", "with_clv", "clv_pos"])
    n, win_rate, avg_mp, avg_clv, *_ = rows[0]
    if n and win_rate is not None and avg_mp is not None:
        gap_pp = round((float(avg_mp) - float(win_rate)) * 100, 2)
        print(f"\n  gap = avg(model_prob) - win_rate = {gap_pp} pp")

    _hdr("6b) Settled M5 by line")
    rows = _rows(
        conn,
        """
        SELECT
            COALESCE(line, -1) AS line,
            COUNT(*) AS n,
            SUM(CASE WHEN result = 1 THEN 1 ELSE 0 END) AS wins,
            ROUND(AVG(CASE WHEN result = 1 THEN 1.0 ELSE 0.0 END), 4) AS win_rate,
            ROUND(AVG(model_prob), 4) AS avg_model_prob,
            ROUND(AVG(clv), 4) AS avg_clv
        FROM paper_bets
        WHERE market_id = 5 AND result IS NOT NULL
        GROUP BY COALESCE(line,-1)
        ORDER BY line
        """,
    )
    _table(rows, ["line", "n", "wins", "win_rate", "avg_model_prob", "avg_clv"])

    _hdr("6c) Settled M5 by model_source / note")
    rows = _rows(
        conn,
        """
        SELECT
            COALESCE(pb.model_source,'(null)') AS src,
            COALESCE(pb.note,'(null)') AS note,
            COUNT(*) AS n,
            ROUND(AVG(CASE WHEN pb.result = 1 THEN 1.0 ELSE 0.0 END), 4) AS win_rate,
            ROUND(AVG(pb.model_prob), 4) AS avg_model_prob,
            ROUND(AVG(pb.clv), 4) AS avg_clv
        FROM paper_bets pb
        WHERE pb.market_id = 5 AND pb.result IS NOT NULL
        GROUP BY COALESCE(pb.model_source,'(null)'), COALESCE(pb.note,'(null)')
        ORDER BY n DESC
        """,
    )
    _table(rows, ["src", "note", "n", "win_rate", "avg_model_prob", "avg_clv"])


def section_edge_concentration(conn: sqlite3.Connection, edge_threshold: float) -> None:
    _hdr(f"7) High-edge M5 concentration (edge >= {edge_threshold})")
    rows = _rows(
        conn,
        """
        SELECT
            COALESCE(line,-1) AS line,
            SUM(CASE WHEN p_ref_novig IS NULL THEN 1 ELSE 0 END) AS no_p_ref,
            SUM(CASE WHEN bookmaker_ref_id = bookmaker_exec_id THEN 1 ELSE 0 END) AS self_ref,
            SUM(CASE WHEN bookmaker_ref_id = 4 THEN 1 ELSE 0 END) AS pinnacle_ref,
            SUM(CASE WHEN COALESCE(model_source,'') = 'heuristic_fallback' THEN 1 ELSE 0 END) AS heuristic,
            SUM(CASE WHEN COALESCE(note,'') LIKE '%stage-b%' THEN 1 ELSE 0 END) AS stage_b,
            COUNT(*) AS n
        FROM prematch_value_signals
        WHERE market_id = 5 AND edge >= ?
        GROUP BY COALESCE(line,-1)
        ORDER BY line
        """,
        (edge_threshold,),
    )
    _table(rows, ["line", "no_p_ref", "self_ref", "pinnacle_ref", "heuristic", "stage_b", "n"])


def section_m31_cross_reference(conn: sqlite3.Connection, top_n: int) -> None:
    _hdr("8) M31 quick cross-reference (evidence for separate bug)")
    total = _rows(conn, "SELECT COUNT(*) FROM prematch_value_signals WHERE market_id = 31")[0][0]
    self_ref_100 = _rows(
        conn,
        """
        SELECT COUNT(*) FROM prematch_value_signals
        WHERE market_id = 31
          AND bookmaker_ref_id = bookmaker_exec_id
          AND bookmaker_ref_id = 100
        """,
    )[0][0]
    heuristic = _rows(
        conn,
        """
        SELECT COUNT(*) FROM prematch_value_signals
        WHERE market_id = 31 AND COALESCE(model_source,'') = 'heuristic_fallback'
        """,
    )[0][0]
    fair_low = _rows(
        conn,
        """
        SELECT COUNT(*) FROM prematch_value_signals
        WHERE market_id = 31 AND fair_odds IS NOT NULL AND fair_odds <= 1.05
        """,
    )[0][0]
    big_edge = _rows(
        conn,
        """
        SELECT COUNT(*) FROM prematch_value_signals
        WHERE market_id = 31 AND edge >= 1.0
        """,
    )[0][0]
    print(f"  M31 total signals:               {total}")
    print(f"  self-ref (ref==exec==100):       {self_ref_100}")
    print(f"  model_source=heuristic_fallback: {heuristic}")
    print(f"  fair_odds <= 1.05:               {fair_low}")
    print(f"  edge >= 1.0 (>=100% implied):    {big_edge}")

    picked = _rows(conn, "SELECT COUNT(*) FROM paper_bets WHERE market_id = 31")[0][0]
    print(f"  paper_bets on M31 (picked):      {picked}")

    print()
    print(f"  Top {top_n} M31 signals by edge:")
    rows = _rows(
        conn,
        """
        SELECT id, snapshot_date, fixture_id, selection,
               ROUND(odd_exec,3) exec, ROUND(fair_odds,3) fair,
               ROUND(edge,4) edge, bookmaker_ref_id ref, bookmaker_exec_id exec_bk,
               COALESCE(model_source,'') src
        FROM prematch_value_signals
        WHERE market_id = 31 AND edge IS NOT NULL
        ORDER BY edge DESC
        LIMIT ?
        """,
        (top_n,),
    )
    _table(rows, ["id", "date", "fx", "sel", "exec", "fair", "edge", "ref", "exec_bk", "src"])


def run(db_path: Path, edge_threshold: float, top_n: int) -> int:
    if not db_path.exists():
        print(f"db not found: {db_path}", file=sys.stderr)
        return 2
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA query_only = 1")
    try:
        print(f"audit_m5_fair_odds db={db_path}")
        section_signals_by_line(conn)
        section_ref_vs_exec(conn)
        section_model_source(conn)
        section_top_outliers(conn, top_n)
        section_picked_vs_not(conn)
        section_settled_stats(conn)
        section_edge_concentration(conn, edge_threshold)
        section_m31_cross_reference(conn, top_n)
    finally:
        conn.close()
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db", default=str(DEFAULT_DB))
    p.add_argument("--edge-threshold", type=float, default=0.25)
    p.add_argument("--top-n", type=int, default=20)
    args = p.parse_args()
    return run(Path(args.db), args.edge_threshold, args.top_n)


if __name__ == "__main__":
    raise SystemExit(main())
