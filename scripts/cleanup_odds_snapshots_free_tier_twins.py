#!/usr/bin/env python3
"""
One-shot cleanup for odds_snapshots semantic twins left over from the
free_tier -> api_football cutover.

A "twin" here is a row with source='free_tier' that has a matching row
with source='api_football' under the audit key:

    (fixture_id, market_id, line [NULL-safe], selection_key, bookmaker_id)

When the api_football counterpart exists, api_football is authoritative
(it's the live-capture path post-cutover) and the free_tier row is
redundant. Only those free_tier rows are deleted.

Free_tier rows WITHOUT an api_football twin are untouched — they are a
separate flavor of historical debt (orphan free_tier observations) and
out of scope for this cleanup.

Idempotent: a second run produces zero deletes.
Read-only guard: --dry-run does not write.

Scope prohibited:
  - does not touch pinnacle_fdc / pinnacle_fdc_close rows
  - does not touch betfair_exchange rows
  - does not touch any row where the audit-key twin is absent
  - does not touch fixture_statistics, paper_bets, or any other table

Usage:
    .venv/bin/python scripts/cleanup_odds_snapshots_free_tier_twins.py --dry-run
    .venv/bin/python scripts/cleanup_odds_snapshots_free_tier_twins.py
    .venv/bin/python scripts/cleanup_odds_snapshots_free_tier_twins.py --db path/to.db
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path
from typing import List, Tuple

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = ROOT / "database" / "avenor.db"


TWIN_MATCH_SQL = """
SELECT ft.id, ft.fixture_id, ft.market_id, ft.line, ft.selection_key,
       ft.bookmaker_id, ft.odds, ft.captured_at_utc
FROM odds_snapshots ft
WHERE ft.source = 'free_tier'
  AND EXISTS (
    SELECT 1 FROM odds_snapshots af
    WHERE af.source = 'api_football'
      AND af.fixture_id = ft.fixture_id
      AND af.market_id  = ft.market_id
      AND af.selection_key = ft.selection_key
      AND af.bookmaker_id  = ft.bookmaker_id
      AND ((af.line IS NULL AND ft.line IS NULL) OR af.line = ft.line)
  )
"""


def _candidates(conn: sqlite3.Connection) -> List[Tuple]:
    return conn.execute(TWIN_MATCH_SQL).fetchall()


def _skipped_free_tier_without_twin(conn: sqlite3.Connection) -> int:
    row = conn.execute(
        """
        SELECT COUNT(*) FROM odds_snapshots ft
        WHERE ft.source='free_tier'
          AND NOT EXISTS (
            SELECT 1 FROM odds_snapshots af
            WHERE af.source='api_football'
              AND af.fixture_id=ft.fixture_id
              AND af.market_id=ft.market_id
              AND af.selection_key=ft.selection_key
              AND af.bookmaker_id=ft.bookmaker_id
              AND ((af.line IS NULL AND ft.line IS NULL) OR af.line=ft.line)
          )
        """
    ).fetchone()
    return int(row[0]) if row else 0


def run(db_path: Path, *, dry_run: bool) -> int:
    if not db_path.exists():
        print(f"db not found: {db_path}", file=sys.stderr)
        return 2

    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        total_before = conn.execute("SELECT COUNT(*) FROM odds_snapshots").fetchone()[0]
        ft_total_before = conn.execute(
            "SELECT COUNT(*) FROM odds_snapshots WHERE source='free_tier'"
        ).fetchone()[0]

        candidates = _candidates(conn)
        skipped = _skipped_free_tier_without_twin(conn)

        deleted = 0
        if dry_run:
            conn.execute("BEGIN")
        else:
            conn.execute("BEGIN IMMEDIATE")

        for row in candidates:
            if dry_run:
                deleted += 1
                continue
            conn.execute("DELETE FROM odds_snapshots WHERE id = ?", (row[0],))
            deleted += 1

        if dry_run:
            conn.execute("ROLLBACK")
        else:
            conn.execute("COMMIT")

        total_after = conn.execute("SELECT COUNT(*) FROM odds_snapshots").fetchone()[0]
        ft_total_after = conn.execute(
            "SELECT COUNT(*) FROM odds_snapshots WHERE source='free_tier'"
        ).fetchone()[0]

        print("=" * 72)
        print(f"cleanup_odds_snapshots_free_tier_twins (dry_run={dry_run})")
        print("=" * 72)
        print(f"  odds_snapshots total (before):      {total_before}")
        print(f"  odds_snapshots total (after):       {total_after}")
        print(f"  free_tier rows (before):            {ft_total_before}")
        print(f"  free_tier rows (after):             {ft_total_after}")
        print()
        print(f"  candidate twins (free_tier w/ af):  {len(candidates)}")
        print(f"  deleted:                            {deleted}")
        print(f"  skipped (free_tier w/o twin):       {skipped}  [out of scope]")
        print(f"  unresolved:                         0")
        print()
        if candidates:
            print("  sample (first 5):")
            for r in candidates[:5]:
                print(
                    f"    id={r[0]} fixture={r[1]} mkt={r[2]} line={r[3]} "
                    f"sel={r[4]} bk={r[5]} odds={r[6]}"
                )
        return 0
    finally:
        conn.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default=str(DEFAULT_DB), help="path to sqlite db")
    parser.add_argument("--dry-run", action="store_true", help="print plan without writing")
    args = parser.parse_args()
    return run(Path(args.db), dry_run=args.dry_run)


if __name__ == "__main__":
    raise SystemExit(main())
