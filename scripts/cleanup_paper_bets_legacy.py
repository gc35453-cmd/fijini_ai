#!/usr/bin/env python3
"""
One-shot idempotent cleanup for legacy paper_bets data.

C1: Neutralize duplicate active exposure (same fixture+market+selection, multiple
    unsettled non-skipped bets).  Keeps the earliest bet per group as canonical;
    marks later duplicates as execution_status='skipped', executed_odds=NULL.
    Never touches already-settled bets (result IS NOT NULL).

C2: Backfill odds_source on legacy bets (NULL) using deterministic evidence from
    odds_snapshots.  Only fills when exactly one distinct source matches the bet's
    fixture+market+bookmaker.  Ambiguous or unmatched rows stay NULL.

Both operations are fully idempotent: re-running produces 0 changes.

Usage:
    .venv/bin/python scripts/cleanup_paper_bets_legacy.py [--db PATH] [--dry-run]
"""
from __future__ import annotations

import argparse
import os
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def cleanup_duplicate_active_exposure(conn: sqlite3.Connection) -> int:
    """C1: Neutralize duplicate active bets on the same outcome.

    For each group (fixture_id, market_id, selection) with >1 unsettled,
    non-skipped bet, keep the one with the lowest id (earliest pick) and
    mark the rest as skipped.

    Returns the number of bets neutralized.
    """
    # Find groups with duplicates among unsettled, non-skipped bets
    dupes = conn.execute(
        """
        SELECT id FROM paper_bets
        WHERE result IS NULL
          AND (execution_status IS NULL OR execution_status != 'skipped')
          AND id NOT IN (
              -- Keep the canonical (min id) per group
              SELECT MIN(id) FROM paper_bets
              WHERE result IS NULL
                AND (execution_status IS NULL OR execution_status != 'skipped')
              GROUP BY fixture_id, market_id, selection
          )
          AND (fixture_id, market_id, selection) IN (
              -- Only groups with >1 active bet
              SELECT fixture_id, market_id, selection FROM paper_bets
              WHERE result IS NULL
                AND (execution_status IS NULL OR execution_status != 'skipped')
              GROUP BY fixture_id, market_id, selection
              HAVING COUNT(*) > 1
          )
        """
    ).fetchall()

    if not dupes:
        return 0

    ids = [row[0] for row in dupes]
    placeholders = ",".join("?" * len(ids))
    conn.execute(
        f"""
        UPDATE paper_bets
        SET execution_status = 'skipped', executed_odds = NULL
        WHERE id IN ({placeholders})
          AND result IS NULL
        """,
        ids,
    )
    changed = conn.execute("SELECT changes()").fetchone()[0]
    return changed


def backfill_odds_source(conn: sqlite3.Connection) -> int:
    """C2: Backfill odds_source for legacy bets using odds_snapshots evidence.

    Only fills when exactly one distinct source matches the bet's
    (fixture_id, market_id, bookmaker_exec_id) in odds_snapshots.
    Ambiguous or unmatched rows stay NULL.

    Returns the number of bets updated.
    """
    # Check if odds_source column exists
    cols = {row[1] for row in conn.execute("PRAGMA table_info(paper_bets)").fetchall()}
    if "odds_source" not in cols:
        return 0

    # Check if odds_snapshots table exists
    has_os = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='odds_snapshots'"
    ).fetchone()
    if not has_os:
        return 0

    conn.execute(
        """
        UPDATE paper_bets
        SET odds_source = (
            SELECT DISTINCT os.source FROM odds_snapshots os
            WHERE os.fixture_id = paper_bets.fixture_id
              AND os.market_id = paper_bets.market_id
              AND os.bookmaker_id = paper_bets.bookmaker_exec_id
            LIMIT 1
        )
        WHERE odds_source IS NULL
          AND (
              SELECT COUNT(DISTINCT os.source) FROM odds_snapshots os
              WHERE os.fixture_id = paper_bets.fixture_id
                AND os.market_id = paper_bets.market_id
                AND os.bookmaker_id = paper_bets.bookmaker_exec_id
          ) = 1
        """
    )
    changed = conn.execute("SELECT changes()").fetchone()[0]
    return changed


def main() -> None:
    parser = argparse.ArgumentParser(description="Legacy paper_bets cleanup (C1+C2)")
    parser.add_argument(
        "--db",
        default=os.environ.get("DATABASE_PATH", str(ROOT / "database" / "avenor.db")),
        help="Path to SQLite database",
    )
    parser.add_argument("--dry-run", action="store_true", help="Report only, don't commit")
    args = parser.parse_args()

    conn = sqlite3.connect(args.db, isolation_level="DEFERRED")
    try:
        c1 = cleanup_duplicate_active_exposure(conn)
        c2 = backfill_odds_source(conn)

        if args.dry_run:
            conn.rollback()
            print(f"[DRY-RUN] C1 would neutralize {c1} duplicate(s), C2 would backfill {c2} row(s)")
        else:
            conn.commit()
            print(f"C1: neutralized {c1} duplicate active bet(s)")
            print(f"C2: backfilled odds_source on {c2} bet(s)")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
