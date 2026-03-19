#!/usr/bin/env python
"""Backfill agent_predictions_log by running the orchestrator on historical FT fixtures.

Iterates over finished matches in fixtures_results, calls the DebateOrchestrator
with skip_context=True (no Gemini API calls), and persists each agent's raw
prediction via the built-in _log_predictions mechanism.

Usage::

    # All FT fixtures (default: market 1, all leagues)
    .venv/bin/python scripts/backfill_predictions.py

    # Specific league and market
    .venv/bin/python scripts/backfill_predictions.py --league-id 78 --market-id 1

    # Limit to N fixtures (useful for testing)
    .venv/bin/python scripts/backfill_predictions.py --limit 50

    # Resume from a specific fixture_id
    .venv/bin/python scripts/backfill_predictions.py --after 1388000
"""
from __future__ import annotations

import argparse
import logging
import sqlite3
import sys
import time
from pathlib import Path

# Ensure project root is on sys.path.
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from backend.agents.orchestrator import DebateOrchestrator
from backend.agents.schemas import MarketType
from backend.database import DATABASE_PATH

logger = logging.getLogger(__name__)


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Backfill agent_predictions_log")
    p.add_argument("--league-id", type=int, default=None, help="Filter by league_id")
    p.add_argument("--market-id", type=int, default=1, help="Market (1=MW, 5=O/U2.5, 8=BTTS)")
    p.add_argument("--limit", type=int, default=None, help="Process at most N fixtures")
    p.add_argument("--after", type=int, default=None, help="Only fixtures with fixture_id > this value")
    p.add_argument("--db", type=str, default=None, help="Override database path")
    p.add_argument("--batch-size", type=int, default=100, help="Log progress every N fixtures")
    return p.parse_args()


def _load_fixture_ids(
    conn: sqlite3.Connection,
    *,
    league_id: int | None,
    after: int | None,
    limit: int | None,
) -> list[int]:
    """Fetch FT fixture_ids, optionally filtered by league and offset."""
    sql = "SELECT fixture_id FROM fixtures_results WHERE UPPER(status) = 'FT'"
    params: list = []

    if league_id is not None:
        sql += " AND league_id = ?"
        params.append(league_id)
    if after is not None:
        sql += " AND fixture_id > ?"
        params.append(after)

    sql += " ORDER BY fixture_id"

    if limit is not None:
        sql += " LIMIT ?"
        params.append(limit)

    return [r[0] for r in conn.execute(sql, params).fetchall()]


def _load_already_done(conn: sqlite3.Connection, market_id: int) -> set[int]:
    """Return fixture_ids that already have predictions for the given market."""
    try:
        rows = conn.execute(
            "SELECT DISTINCT fixture_id FROM agent_predictions_log WHERE market_id = ?",
            (market_id,),
        ).fetchall()
        return {r[0] for r in rows}
    except sqlite3.OperationalError:
        return set()  # table doesn't exist yet


def main() -> None:
    args = _parse_args()
    logging.basicConfig(
        level=logging.WARNING,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    db_path = args.db or DATABASE_PATH
    conn = sqlite3.connect(db_path, timeout=30)
    conn.execute("PRAGMA journal_mode=WAL;")

    try:
        market = MarketType(args.market_id)
    except ValueError:
        print(f"ERROR: unsupported market_id {args.market_id}")
        sys.exit(1)

    fixture_ids = _load_fixture_ids(
        conn,
        league_id=args.league_id,
        after=args.after,
        limit=args.limit,
    )

    # Skip fixtures already processed (idempotent re-runs).
    already_done = _load_already_done(conn, args.market_id)
    pending = [fid for fid in fixture_ids if fid not in already_done]

    print(
        f"Backfill: {len(pending)} fixtures to process "
        f"({len(fixture_ids)} total FT, {len(already_done)} already done)"
    )
    if not pending:
        print("Nothing to do.")
        return

    # Try importing tqdm for progress bar; fall back to plain counter.
    try:
        from tqdm import tqdm
        iterator = tqdm(pending, desc="Backfilling", unit="fix")
    except ImportError:
        iterator = pending
        print("(install tqdm for a progress bar: pip install tqdm)")

    orch = DebateOrchestrator()
    ok = 0
    errors = 0
    t0 = time.monotonic()

    for i, fid in enumerate(iterator):
        try:
            orch.run_debate_sync(
                conn,
                fixture_id=fid,
                market_id=market,
                decimal_odds=2.0,  # placeholder — agents don't use this
                skip_context=True,
            )
            ok += 1
        except Exception as exc:
            errors += 1
            logger.debug("fixture %d failed: %s", fid, exc)

        # Periodic progress for non-tqdm runs
        if not hasattr(iterator, "set_postfix") and (i + 1) % args.batch_size == 0:
            elapsed = time.monotonic() - t0
            rate = (i + 1) / elapsed if elapsed > 0 else 0
            print(f"  [{i + 1}/{len(pending)}] ok={ok} err={errors} ({rate:.1f} fix/s)")

    elapsed = time.monotonic() - t0
    print(
        f"\nDone: {ok} ok, {errors} errors in {elapsed:.1f}s "
        f"({ok / elapsed:.1f} fix/s)"
    )

    # Final count
    try:
        total = conn.execute(
            "SELECT COUNT(*) FROM agent_predictions_log WHERE market_id = ?",
            (args.market_id,),
        ).fetchone()[0]
        print(f"Total rows in agent_predictions_log (market {args.market_id}): {total}")
    except sqlite3.OperationalError:
        pass

    conn.close()


if __name__ == "__main__":
    main()
