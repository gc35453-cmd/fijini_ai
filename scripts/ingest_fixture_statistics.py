"""Ingest fixture match statistics from API-Football into fixture_statistics table.

Usage:
    .venv/bin/python -m scripts.ingest_fixture_statistics
    .venv/bin/python -m scripts.ingest_fixture_statistics --max-api-calls 50
    .venv/bin/python -m scripts.ingest_fixture_statistics --backfill
"""
from __future__ import annotations

import argparse
import logging
import os
import sqlite3
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from backend.services import unified_data_source as data_source
from backend.services import fixture_statistics_service
from backend.services.sqlite_path import normalize_sqlite_path

logger = logging.getLogger(__name__)

DEFAULT_DB_PATH = os.getenv("DATABASE_PATH", "database/avenor.db")
DEFAULT_MAX_API_CALLS = 100
# Rate-limit delay between API calls (seconds).
API_CALL_DELAY_SECONDS = 1.0


def _utc_now_z() -> str:
    return (
        datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def _get_ft_fixture_ids(
    conn: sqlite3.Connection,
    *,
    backfill: bool = False,
    league_id: Optional[int] = None,
) -> List[int]:
    """Get fixture IDs from fixtures_results with FT status.

    When ``backfill=True``, returns all FT fixtures.
    When ``backfill=False``, returns only fixtures from the last 7 days.
    When ``league_id`` is set, filters to that league only.
    """
    prev_factory = conn.row_factory
    conn.row_factory = sqlite3.Row
    try:
        base = "SELECT fixture_id FROM fixtures_results WHERE UPPER(COALESCE(status, '')) = 'FT'"
        params: list = []
        if not backfill:
            base += " AND kickoff_utc >= date('now', '-7 days')"
        if league_id is not None:
            base += " AND league_id = ?"
            params.append(league_id)
        rows = conn.execute(base, params).fetchall()
        return [int(row["fixture_id"]) for row in rows]
    finally:
        conn.row_factory = prev_factory


def ingest_statistics(
    *,
    db_path_raw: str,
    max_api_calls: int = DEFAULT_MAX_API_CALLS,
    backfill: bool = False,
    league_id: Optional[int] = None,
) -> Dict[str, Any]:
    """Main ingestion function. Returns summary dict."""
    db_path = normalize_sqlite_path(db_path_raw)
    conn = sqlite3.connect(db_path)
    try:
        fixture_statistics_service.ensure_fixture_statistics_schema(conn)
        conn.commit()

        ft_fixture_ids = _get_ft_fixture_ids(conn, backfill=backfill, league_id=league_id)
        missing_ids = fixture_statistics_service.get_fixture_ids_missing_statistics(
            conn, ft_fixture_ids
        )

        total_candidates = len(ft_fixture_ids)
        total_missing = len(missing_ids)
        to_process = missing_ids[:max_api_calls]

        api_calls = 0
        teams_upserted = 0
        errors: List[Dict[str, Any]] = []

        for fixture_id in to_process:
            try:
                # Fetch team names and resolve to API IDs
                cursor = conn.execute(
                    "SELECT home_team, away_team FROM fixtures_results WHERE fixture_id = ?",
                    (fixture_id,)
                )
                fixture_details = cursor.fetchone()

                if not fixture_details:
                    logger.warning("Fixture details not found for fixture_id=%s, skipping statistics ingestion.", fixture_id)
                    continue

                from backend.services.free_tier_provider.team_mapper import get_api_team_id
                home_api_id = get_api_team_id(fixture_details[0])
                away_api_id = get_api_team_id(fixture_details[1])

                response = data_source.get_fixture_statistics(
                    fixture_id=fixture_id,
                    home_api_id=home_api_id,
                    away_api_id=away_api_id
                )
                api_calls += 1

                if response:
                    count = fixture_statistics_service.ingest_statistics_for_fixture(
                        conn,
                        fixture_id=fixture_id,
                        api_response=response,
                        ingested_at_utc=_utc_now_z(),
                    )
                    teams_upserted += count
                    conn.commit()
                else:
                    logger.debug("No statistics returned for fixture_id=%s", fixture_id)

                if api_calls < len(to_process):
                    time.sleep(API_CALL_DELAY_SECONDS)

            except Exception as exc:
                logger.warning(
                    "Failed to ingest statistics for fixture_id=%s: %s",
                    fixture_id,
                    exc,
                )
                errors.append({"fixture_id": fixture_id, "error": str(exc)})

        return {
            "total_ft_fixtures": total_candidates,
            "missing_statistics": total_missing,
            "api_calls_made": api_calls,
            "teams_upserted": teams_upserted,
            "errors": errors,
            "budget_remaining": max(0, max_api_calls - api_calls),
        }
    finally:
        conn.close()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    parser = argparse.ArgumentParser(description="Ingest fixture match statistics from API-Football.")
    parser.add_argument(
        "--db-path",
        default=DEFAULT_DB_PATH,
        help="Path to SQLite database (default: DATABASE_PATH env or database/avenor.db)",
    )
    parser.add_argument(
        "--max-api-calls",
        type=int,
        default=DEFAULT_MAX_API_CALLS,
        help=f"Maximum API calls to make (default: {DEFAULT_MAX_API_CALLS})",
    )
    parser.add_argument(
        "--backfill",
        action="store_true",
        help="Process all FT fixtures (not just last 7 days)",
    )
    parser.add_argument(
        "--league-id",
        type=int,
        default=None,
        help="Filter to a specific league ID",
    )
    args = parser.parse_args()

    summary = ingest_statistics(
        db_path_raw=str(args.db_path),
        max_api_calls=int(args.max_api_calls),
        backfill=bool(args.backfill),
        league_id=args.league_id,
    )

    print(
        f"fixture_statistics_ingest "
        f"ft_fixtures={summary['total_ft_fixtures']} "
        f"missing={summary['missing_statistics']} "
        f"api_calls={summary['api_calls_made']} "
        f"teams_upserted={summary['teams_upserted']} "
        f"errors={len(summary['errors'])} "
        f"budget_remaining={summary['budget_remaining']}"
    )


if __name__ == "__main__":
    main()
