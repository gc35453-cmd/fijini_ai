#!/usr/bin/env python
"""Fetch pre-match odds from API-Football and persist into odds_snapshots.

API-Football only serves odds for upcoming/scheduled fixtures (not finished).
This script targets fixtures in fixtures_results that have NOT been played yet
(status != 'FT'), fetches pre-match odds from Bet365/Pinnacle, and stores them
so they are available when the match finishes and we run the Optuna pipeline.

Strategy for building Optuna training data:
  1. Run this script regularly (daily/weekly) to capture odds BEFORE kickoff
  2. After matches finish, run backfill_predictions.py to generate agent predictions
  3. Run optimize_consensus.py on the accumulated data

For one-shot bulk fetching, use --status NS to grab all upcoming matches.

Usage::

    # Fetch odds for all upcoming Bundesliga fixtures
    .venv/bin/python scripts/fetch_historical_odds.py --league-id 78 --season 2025

    # All leagues, all upcoming fixtures
    .venv/bin/python scripts/fetch_historical_odds.py --all-leagues --season 2025

    # Limit to 50 fixtures (budget control)
    .venv/bin/python scripts/fetch_historical_odds.py --league-id 39 --season 2025 --limit 50

    # Also include 1xBet (bookmaker 11) for the execution bookmaker
    .venv/bin/python scripts/fetch_historical_odds.py --league-id 78 --season 2025 \\
        --bookmakers 4,8,11

    # Dry run — show what would be fetched without calling the API
    .venv/bin/python scripts/fetch_historical_odds.py --all-leagues --season 2025 --dry-run

    # Force re-fetch odds (updates captured_at_utc to now, required for daily pipeline)
    .venv/bin/python scripts/fetch_historical_odds.py --all-leagues --season 2025 --force

Note: API-Football does NOT return odds for already-finished (FT) fixtures.
      Historical odds must be captured BEFORE kickoff.
"""
from __future__ import annotations

import argparse
import logging
import os
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional, Set

import requests

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

# Load .env if python-dotenv is available
try:
    from dotenv import load_dotenv
    load_dotenv(PROJECT_ROOT / ".env")
except ImportError:
    pass

from backend.database import DATABASE_PATH
from backend.services.odds_snapshots_service import (
    normalize_odds_payload,
    persist_odds_snapshots,
)

logger = logging.getLogger(__name__)

API_BASE = "https://v3.football.api-sports.io"

# Default bookmakers: Pinnacle (4), Bet365 (8), 1xBet (11)
DEFAULT_BOOKMAKERS = {4, 8, 11}

# Markets to fetch: Match Winner (1), O/U Goals (5), BTTS (8),
# Double Chance (10), Asian Handicap (31), Corners O/U (45), Cards O/U (80)
TARGET_MARKETS = [1, 5, 8, 10, 31, 45, 80]

# Supported leagues
LEAGUES = {
    39: "Premier League",
    78: "Bundesliga",
    135: "Serie A",
    140: "La Liga",
    88: "Eredivisie",
    61: "Ligue 1",
    71: "Brasileirão",
    203: "Süper Lig",
    94: "Primeira Liga",
}

# Rate limiting — Pro plan allows 30 req/min
REQUESTS_PER_MINUTE = 28
DELAY_BETWEEN_REQUESTS = 60.0 / REQUESTS_PER_MINUTE  # ~2.1s


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Fetch pre-match odds from API-Football")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--league-id", type=int, help="Single league ID")
    g.add_argument("--all-leagues", action="store_true", help="All supported leagues")
    p.add_argument("--season", type=int, required=True, help="Season year (e.g. 2025)")
    p.add_argument(
        "--bookmakers", type=str, default=None,
        help="Comma-separated bookmaker IDs (default: 4,8,11 = Pinnacle,Bet365,1xBet)",
    )
    p.add_argument("--limit", type=int, default=None, help="Max fixtures per league")
    p.add_argument("--status", type=str, default="NS",
                    help="Fixture status filter (default: NS). Use 'ALL' for any non-FT status")
    p.add_argument("--db", type=str, default=None, help="Override database path")
    p.add_argument("--dry-run", action="store_true", help="Show plan without API calls")
    p.add_argument("--delay", type=float, default=DELAY_BETWEEN_REQUESTS,
                    help=f"Seconds between API calls (default: {DELAY_BETWEEN_REQUESTS:.1f})")
    p.add_argument("--force", action="store_true",
                    help="Re-fetch odds even for fixtures that already have them (updates captured_at_utc)")
    return p.parse_args()


def _get_api_key() -> str:
    key = (os.getenv("API_FOOTBALL_KEY") or "").strip()
    if not key or key == "tu_api_key":
        print("ERROR: API_FOOTBALL_KEY not set or invalid.")
        sys.exit(1)
    return key


def _api_request(
    session: requests.Session,
    api_key: str,
    endpoint: str,
    params: Dict[str, Any],
) -> tuple[Dict[str, Any], int]:
    """Single API-Football request with retry on 429/5xx.

    Returns (json_data, remaining_daily_requests).
    """
    url = f"{API_BASE}/{endpoint}"
    headers = {
        "x-apisports-key": api_key,
        "x-rapidapi-host": "v3.football.api-sports.io",
    }

    for attempt in range(3):
        try:
            r = session.get(url, headers=headers, params=params, timeout=15)

            # Parse remaining daily quota
            remaining = -1
            for h in ["x-ratelimit-requests-remaining", "x-ratelimit-remaining"]:
                val = r.headers.get(h)
                if val is not None:
                    try:
                        remaining = int(val)
                    except ValueError:
                        pass
                    break

            if r.status_code == 429:
                wait = 60
                logger.warning("Rate limited (429). Waiting %ds...", wait)
                time.sleep(wait)
                continue

            if 500 <= r.status_code < 600:
                wait = 2 ** attempt
                logger.warning("Server error %d. Retry in %ds...", r.status_code, wait)
                time.sleep(wait)
                continue

            r.raise_for_status()
            return r.json(), remaining

        except requests.RequestException as exc:
            if attempt < 2:
                time.sleep(2 ** attempt)
                continue
            raise RuntimeError(f"API request failed after 3 attempts: {exc}") from exc

    raise RuntimeError("API request failed after 3 attempts")


def _load_fixture_ids(
    conn: sqlite3.Connection,
    league_id: int,
    season: int,
    status_filter: str,
    limit: Optional[int],
) -> list[tuple[int, str, str]]:
    """Load (fixture_id, home_team, away_team) for fixtures matching status filter."""
    if status_filter.upper() == "ALL":
        sql = """
            SELECT fixture_id, home_team, away_team
            FROM fixtures_results
            WHERE UPPER(status) != 'FT'
              AND league_id = ?
              AND season = ?
            ORDER BY fixture_id
        """
    else:
        sql = """
            SELECT fixture_id, home_team, away_team
            FROM fixtures_results
            WHERE UPPER(status) = ?
              AND league_id = ?
              AND season = ?
            ORDER BY fixture_id
        """
    params: list = []
    if status_filter.upper() != "ALL":
        params.append(status_filter.upper())
    params.extend([league_id, season])

    if limit is not None:
        sql += " LIMIT ?"
        params.append(limit)

    return conn.execute(sql, params).fetchall()


def _already_have_odds(conn: sqlite3.Connection, fixture_id: int, bookmaker_ids: Set[int]) -> bool:
    """Check if we already have market 1 odds for this fixture from any target bookmaker."""
    placeholders = ",".join("?" * len(bookmaker_ids))
    row = conn.execute(
        f"""
        SELECT 1 FROM odds_snapshots
        WHERE fixture_id = ? AND market_id = 1 AND bookmaker_id IN ({placeholders})
        LIMIT 1
        """,
        [fixture_id] + list(bookmaker_ids),
    ).fetchone()
    return row is not None


def _fetch_and_store_odds(
    session: requests.Session,
    api_key: str,
    conn: sqlite3.Connection,
    fixture_id: int,
    home_team: str,
    away_team: str,
    bookmaker_ids: Set[int],
    force: bool = False,
) -> tuple[Dict[str, int], int]:
    """Fetch odds for a single fixture and persist to odds_snapshots.

    When force=True, deletes existing odds for this fixture before inserting
    so that captured_at_utc reflects the current timestamp.

    Returns (persist_result, remaining_daily_requests).
    """
    payload, remaining = _api_request(session, api_key, "odds", {"fixture": fixture_id})

    captured_at = (
        datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )

    rows = normalize_odds_payload(
        fixture_id=fixture_id,
        payload=payload,
        source="api_football",
        home_team=home_team,
        away_team=away_team,
        allowed_bookmaker_ids=list(bookmaker_ids),
        allowed_market_ids=TARGET_MARKETS,
    )

    if not rows:
        return {"inserted": 0, "updated": 0, "skipped": 0}, remaining

    if force:
        bk_placeholders = ",".join("?" * len(bookmaker_ids))
        conn.execute(
            f"DELETE FROM odds_snapshots WHERE fixture_id = ? AND bookmaker_id IN ({bk_placeholders})",
            [fixture_id] + list(bookmaker_ids),
        )

    result = persist_odds_snapshots(
        conn=conn,
        rows=rows,
        captured_at_utc=captured_at,
        is_closing=False,  # pre-match snapshot, not closing
    )
    conn.commit()
    return result, remaining


def _process_league(
    session: requests.Session,
    api_key: str,
    conn: sqlite3.Connection,
    league_id: int,
    season: int,
    bookmaker_ids: Set[int],
    status_filter: str,
    limit: Optional[int],
    dry_run: bool,
    delay: float,
    force: bool = False,
) -> Dict[str, int]:
    """Process fixtures for a single league/season."""
    league_name = LEAGUES.get(league_id, f"League {league_id}")
    fixtures = _load_fixture_ids(conn, league_id, season, status_filter, limit)

    if force:
        # Re-fetch all fixtures, delete existing odds first per fixture
        pending = [(fid, home, away) for fid, home, away in fixtures]
    else:
        # Skip fixtures that already have odds
        pending = [
            (fid, home, away) for fid, home, away in fixtures
            if not _already_have_odds(conn, fid, bookmaker_ids)
        ]

    existing_count = len(fixtures) - len(pending)
    mode_label = " [FORCE]" if force else ""
    print(
        f"\n{'=' * 50}\n"
        f"{league_name} ({league_id}) — Season {season} — Status: {status_filter}{mode_label}\n"
        f"  Total matching: {len(fixtures)}, Already have odds: {existing_count}, "
        f"To fetch: {len(pending)}"
    )

    if dry_run:
        print("  [DRY RUN] Would fetch odds for these fixtures:")
        for fid, home, away in pending[:10]:
            print(f"    {fid}: {home} vs {away}")
        if len(pending) > 10:
            print(f"    ... and {len(pending) - 10} more")
        return {"fetched": 0, "inserted": 0, "skipped_existing": len(fixtures) - len(pending)}

    if not pending:
        print("  Nothing to fetch.")
        return {"fetched": 0, "inserted": 0, "skipped_existing": len(fixtures)}

    # Try importing tqdm
    try:
        from tqdm import tqdm
        iterator = tqdm(pending, desc=f"  {league_name}", unit="fix")
    except ImportError:
        iterator = pending

    fetched = 0
    inserted = 0
    no_odds = 0
    errors = 0
    api_calls = 0
    last_remaining = -1

    for i, (fid, home, away) in enumerate(iterator):
        try:
            result, last_remaining = _fetch_and_store_odds(
                session, api_key, conn, fid, home, away, bookmaker_ids,
                force=force,
            )
            fetched += 1
            ins = result.get("inserted", 0)
            inserted += ins
            if ins == 0:
                no_odds += 1
            api_calls += 1

            if hasattr(iterator, "set_postfix"):
                iterator.set_postfix(ins=inserted, rem=last_remaining)

            # Rate limiting
            if i < len(pending) - 1:
                time.sleep(delay)

            # Safety: stop if daily quota is running low
            if 0 < last_remaining < 100:
                print(f"\n  WARNING: Only {last_remaining} API calls remaining. Stopping.")
                break

        except Exception as exc:
            errors += 1
            logger.debug("fixture %d failed: %s", fid, exc)

        # Progress for non-tqdm
        if not hasattr(iterator, "set_postfix") and (i + 1) % 25 == 0:
            print(f"    [{i + 1}/{len(pending)}] ok={fetched} err={errors} ins={inserted}")

    print(
        f"  Done: {fetched} fetched ({no_odds} without odds), "
        f"{inserted} odds inserted, {errors} errors, {api_calls} API calls"
    )
    if last_remaining >= 0:
        print(f"  API daily quota remaining: {last_remaining}")
    return {"fetched": fetched, "inserted": inserted, "errors": errors, "no_odds": no_odds}


def main() -> None:
    args = _parse_args()
    logging.basicConfig(
        level=logging.WARNING,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    db_path = args.db or DATABASE_PATH
    conn = sqlite3.connect(db_path, timeout=30)
    conn.execute("PRAGMA journal_mode=WAL;")

    # Parse bookmaker IDs
    if args.bookmakers:
        bookmaker_ids = {int(x.strip()) for x in args.bookmakers.split(",")}
    else:
        bookmaker_ids = DEFAULT_BOOKMAKERS

    # Determine leagues
    if args.all_leagues:
        league_ids = list(LEAGUES.keys())
    else:
        league_ids = [args.league_id]

    bk_names = {4: "Pinnacle", 8: "Bet365", 11: "1xBet"}
    bk_display = [f"{bk_names.get(b, b)} ({b})" for b in sorted(bookmaker_ids)]

    print(f"Bookmakers: {', '.join(bk_display)}")
    print(f"Markets: {TARGET_MARKETS}")
    print(f"Leagues: {[LEAGUES.get(lid, lid) for lid in league_ids]}")
    print(f"Season: {args.season}")
    print(f"Status filter: {args.status}")
    if args.force:
        print("Force mode: ON (will re-fetch and update captured_at_utc)")
    print(f"Rate limit delay: {args.delay:.1f}s between calls")

    if not args.dry_run:
        api_key = _get_api_key()
    else:
        api_key = "dry_run"

    total_fetched = 0
    total_inserted = 0

    with requests.Session() as session:
        for league_id in league_ids:
            result = _process_league(
                session, api_key, conn, league_id, args.season,
                bookmaker_ids, args.status, args.limit, args.dry_run, args.delay,
                force=args.force,
            )
            total_fetched += result.get("fetched", 0)
            total_inserted += result.get("inserted", 0)

    # Final summary
    total_odds = conn.execute("SELECT COUNT(*) FROM odds_snapshots").fetchone()[0]
    total_fixtures_with_odds = conn.execute(
        "SELECT COUNT(DISTINCT fixture_id) FROM odds_snapshots WHERE market_id = 1"
    ).fetchone()[0]

    print(f"\n{'=' * 50}")
    print("SUMMARY")
    print(f"  Fetched: {total_fetched} fixtures")
    print(f"  Inserted: {total_inserted} odds rows")
    print(f"  Total odds_snapshots rows: {total_odds}")
    print(f"  Fixtures with market 1 odds: {total_fixtures_with_odds}")

    conn.close()


if __name__ == "__main__":
    main()
