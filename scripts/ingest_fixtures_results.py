
from __future__ import annotations

import os
import sqlite3
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

import requests
from backend.services.unified_data_source import fetch_json as proxy_fetch_json

from scripts.papertrade_value_signals import is_final_status

BASE_URL = "https://v3.football.api-sports.io"
REQUEST_TIMEOUT_SECONDS = 15
API_CALL_DELAY_SECONDS = 1.2  # respect API-Football rate limits

# Provider-cutover guardrail.
#
# The free_tier provider (football-data.org) synthesizes fixture_ids of the
# form 9{YYMMDD}{home_id%1000:03d}{away_id%1000:03d} — i.e. >= 9e12. These
# live in a separate namespace from real API-Football fixture_ids and cannot
# be reconciled technically; they must be reconciled semantically by the
# cleanup script. To prevent silent reintroduction of stale synthetic rows
# after the 2026-03 cutover, upsert_fixture_result rejects any row with a
# synthetic fixture_id unless DATA_SOURCE_MODE='free_tier' (the only mode
# allowed to emit them) or the ALLOW_SYNTHETIC_FIXTURE_IDS env override is
# set (explicit, reviewed backfill flows).
SYNTHETIC_FIXTURE_ID_THRESHOLD = 9_000_000_000_000


@dataclass(frozen=True)
class Config:
    api_key: str
    database_path: str
    league_id: int
    season: int
    past_days: int
    days_ahead: int
    reference_date: str
    base_url: str = BASE_URL


def utc_today_iso() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def utc_now_iso() -> str:
    return (
        datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def parse_iso_date(value: str) -> str:
    return date.fromisoformat(value).isoformat()


def parse_int(value: Any) -> Optional[int]:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def resolve_sqlite_path(database_url: str) -> str:
    if not database_url.startswith("sqlite:///"):
        raise ValueError("DATABASE_URL must start with sqlite:///")

    raw_path = database_url.replace("sqlite:///", "", 1)
    if raw_path == ":memory:":
        return raw_path

    if os.path.isabs(raw_path):
        return raw_path

    project_root = Path(__file__).resolve().parent.parent
    return str((project_root / raw_path).resolve())


def load_config_from_env(env: Mapping[str, str] = os.environ) -> Config:
    from backend.config import DATA_SOURCE_MODE
    api_key = env.get("API_FOOTBALL_KEY", "").strip()
    if not api_key:
        if DATA_SOURCE_MODE == "free_tier":
            api_key = "free_tier_fake_key"
        else:
            raise RuntimeError("Missing required env var API_FOOTBALL_KEY")

    database_url = env.get("DATABASE_URL", "").strip()
    if not database_url:
        raise RuntimeError("Missing required env var DATABASE_URL")

    league_id = parse_int(env.get("LEAGUE_ID", "78"))
    season = parse_int(env.get("SEASON", "2025"))
    past_days = parse_int(env.get("PAST_DAYS", "7"))
    days_ahead = parse_int(env.get("DAYS_AHEAD", "14"))
    if league_id is None:
        raise RuntimeError("LEAGUE_ID must be an integer")
    if season is None:
        raise RuntimeError("SEASON must be an integer")
    if past_days is None or past_days < 0:
        raise RuntimeError("PAST_DAYS must be a non-negative integer")
    if days_ahead is None or days_ahead < 0:
        raise RuntimeError("DAYS_AHEAD must be a non-negative integer")

    reference_date_raw = env.get("REFERENCE_DATE", utc_today_iso()).strip() or utc_today_iso()
    reference_date = parse_iso_date(reference_date_raw)

    return Config(
        api_key=api_key,
        database_path=resolve_sqlite_path(database_url),
        league_id=league_id,
        season=season,
        past_days=past_days,
        days_ahead=days_ahead,
        reference_date=reference_date,
    )


def build_window(reference_date: str, past_days: int, days_ahead: int) -> Tuple[str, str]:
    base = date.fromisoformat(reference_date)
    start_date = (base - timedelta(days=past_days)).isoformat()
    end_date = (base + timedelta(days=days_ahead)).isoformat()
    return start_date, end_date


def _ensure_extra_columns(conn: sqlite3.Connection) -> None:
    """Add optional columns if missing (schema migration)."""
    cols = {row[1] for row in conn.execute("PRAGMA table_info(fixtures_results)").fetchall()}
    if "home_team_logo" not in cols:
        conn.execute("ALTER TABLE fixtures_results ADD COLUMN home_team_logo TEXT")
    if "away_team_logo" not in cols:
        conn.execute("ALTER TABLE fixtures_results ADD COLUMN away_team_logo TEXT")
    if "referee_id" not in cols:
        conn.execute("ALTER TABLE fixtures_results ADD COLUMN referee_id INTEGER")
    if "referee_name" not in cols:
        conn.execute("ALTER TABLE fixtures_results ADD COLUMN referee_name TEXT")


def create_table_and_indexes(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS fixtures_results (
            fixture_id INTEGER PRIMARY KEY,
            league_id INTEGER NOT NULL,
            season INTEGER NOT NULL,
            kickoff_utc TEXT NOT NULL,
            home_team TEXT NOT NULL,
            away_team TEXT NOT NULL,
            status TEXT NOT NULL,
            goals_home INTEGER,
            goals_away INTEGER,
            updated_at_utc TEXT NOT NULL,
            home_team_logo TEXT,
            away_team_logo TEXT
        )
        """
    )
    _ensure_extra_columns(conn)
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_fixtures_results_fixture_id ON fixtures_results (fixture_id)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_fixtures_results_league_season ON fixtures_results (league_id, season)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_fixtures_results_kickoff_utc ON fixtures_results (kickoff_utc)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_fixtures_results_status ON fixtures_results (status)"
    )


def fetch_json(
    session: requests.Session,
    base_url: str,
    api_key: str,
    endpoint: str,
    params: Mapping[str, Any],
) -> Dict[str, Any]:
    # We ignore session, base_url, api_key since proxy handles mode logic internally
    # but keep signature to avoid changing call sites.
    params_dict = dict(params)
    return proxy_fetch_json(endpoint, params_dict)


def _normalize_fixture_row(
    item: Mapping[str, Any],
    fallback_league_id: int,
    fallback_season: int,
) -> Optional[Dict[str, Any]]:
    fixture_block = item.get("fixture") or {}
    league_block = item.get("league") or {}
    teams_block = item.get("teams") or {}
    goals_block = item.get("goals") or {}

    fixture_id = parse_int(fixture_block.get("id"))
    kickoff_utc = str(fixture_block.get("date") or "").strip()
    referee_raw = str(fixture_block.get("referee") or "").strip()
    home_info = teams_block.get("home") or {}
    away_info = teams_block.get("away") or {}
    home_team = str(home_info.get("name") or "").strip()
    away_team = str(away_info.get("name") or "").strip()
    home_team_logo = str(home_info.get("logo") or "").strip() or None
    away_team_logo = str(away_info.get("logo") or "").strip() or None
    status = str((fixture_block.get("status") or {}).get("short") or "").strip()

    if fixture_id is None or not kickoff_utc or not home_team or not away_team or not status:
        return None

    league_id = parse_int(league_block.get("id")) or fallback_league_id
    season = parse_int(league_block.get("season")) or fallback_season

    if is_final_status(status):
        goals_home = parse_int(goals_block.get("home"))
        goals_away = parse_int(goals_block.get("away"))
    else:
        goals_home = None
        goals_away = None

    return {
        "fixture_id": fixture_id,
        "league_id": league_id,
        "season": season,
        "kickoff_utc": kickoff_utc,
        "home_team": home_team,
        "away_team": away_team,
        "status": status,
        "goals_home": goals_home,
        "goals_away": goals_away,
        "home_team_logo": home_team_logo,
        "away_team_logo": away_team_logo,
        "referee_name": referee_raw or None,
    }


def extract_fixture_rows(
    fixtures_payload: Mapping[str, Any],
    fallback_league_id: int,
    fallback_season: int,
) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for item in fixtures_payload.get("response", []) or []:
        if not isinstance(item, dict):
            continue
        row = _normalize_fixture_row(
            item=item,
            fallback_league_id=fallback_league_id,
            fallback_season=fallback_season,
        )
        if row:
            rows.append(row)
    return rows


def _synthetic_ids_allowed() -> bool:
    """Return True iff the caller is explicitly allowed to emit synthetic ids.

    Free-tier mode is the only production path that legitimately creates them.
    ALLOW_SYNTHETIC_FIXTURE_IDS=1 is an explicit override for one-off backfills
    of legacy free-tier archives, intentionally gated by env so it can't slip
    in via config drift.
    """
    try:
        from backend.config import DATA_SOURCE_MODE
    except Exception:  # noqa: BLE001 — config import failure must not crash ingest tests
        DATA_SOURCE_MODE = os.environ.get("DATA_SOURCE_MODE", "api_football").strip().lower()
    if DATA_SOURCE_MODE == "free_tier":
        return True
    return os.environ.get("ALLOW_SYNTHETIC_FIXTURE_IDS", "").strip() in ("1", "true", "TRUE")


def upsert_fixture_result(
    conn: sqlite3.Connection,
    row: Mapping[str, Any],
    updated_at_utc: str,
) -> str:
    fixture_id = row["fixture_id"]
    if fixture_id >= SYNTHETIC_FIXTURE_ID_THRESHOLD and not _synthetic_ids_allowed():
        raise ValueError(
            f"refusing synthetic fixture_id {fixture_id} "
            f"(>= {SYNTHETIC_FIXTURE_ID_THRESHOLD}) while DATA_SOURCE_MODE is not "
            f"'free_tier'. Set ALLOW_SYNTHETIC_FIXTURE_IDS=1 only for reviewed backfills."
        )
    existing = conn.execute(
        "SELECT 1 FROM fixtures_results WHERE fixture_id = ? LIMIT 1",
        (fixture_id,),
    ).fetchone()

    payload = {
        "fixture_id": row["fixture_id"],
        "league_id": row["league_id"],
        "season": row["season"],
        "kickoff_utc": row["kickoff_utc"],
        "home_team": row["home_team"],
        "away_team": row["away_team"],
        "status": row["status"],
        "goals_home": row["goals_home"],
        "goals_away": row["goals_away"],
        "updated_at_utc": updated_at_utc,
        "home_team_logo": row.get("home_team_logo"),
        "away_team_logo": row.get("away_team_logo"),
        "referee_name": row.get("referee_name"),
    }

    conn.execute(
        """
        INSERT INTO fixtures_results (
            fixture_id,
            league_id,
            season,
            kickoff_utc,
            home_team,
            away_team,
            status,
            goals_home,
            goals_away,
            updated_at_utc,
            home_team_logo,
            away_team_logo,
            referee_name
        )
        VALUES (
            :fixture_id,
            :league_id,
            :season,
            :kickoff_utc,
            :home_team,
            :away_team,
            :status,
            :goals_home,
            :goals_away,
            :updated_at_utc,
            :home_team_logo,
            :away_team_logo,
            :referee_name
        )
        ON CONFLICT(fixture_id)
        DO UPDATE SET
            league_id = excluded.league_id,
            season = excluded.season,
            kickoff_utc = excluded.kickoff_utc,
            home_team = excluded.home_team,
            away_team = excluded.away_team,
            status = excluded.status,
            goals_home = excluded.goals_home,
            goals_away = excluded.goals_away,
            updated_at_utc = excluded.updated_at_utc,
            home_team_logo = excluded.home_team_logo,
            away_team_logo = excluded.away_team_logo,
            referee_name = COALESCE(excluded.referee_name, fixtures_results.referee_name)
        """,
        payload,
    )

    if existing:
        return "updated"
    return "inserted"


def _ingest_single_season(
    conn: sqlite3.Connection,
    session: requests.Session,
    config: Config,
    season: int,
    from_date: str,
    to_date: str,
) -> Dict[str, int]:
    """Fetch and upsert fixtures for a single league+season+date window."""
    payload = fetch_json(
        session=session,
        base_url=config.base_url,
        api_key=config.api_key,
        endpoint="fixtures",
        params={
            "league": config.league_id,
            "season": season,
            "from": from_date,
            "to": to_date,
        },
    )
    rows = extract_fixture_rows(
        fixtures_payload=payload,
        fallback_league_id=config.league_id,
        fallback_season=season,
    )
    updated_at_utc = utc_now_iso()
    inserted = updated = 0
    for row in rows:
        result = upsert_fixture_result(conn=conn, row=row, updated_at_utc=updated_at_utc)
        if result == "inserted":
            inserted += 1
        else:
            updated += 1
    return {"fixtures_processed": len(rows), "rows_inserted": inserted, "rows_updated": updated}


def ingest(config: Config) -> Dict[str, int]:
    from_date, to_date = build_window(
        reference_date=config.reference_date,
        past_days=config.past_days,
        days_ahead=config.days_ahead,
    )

    if config.database_path != ":memory:":
        os.makedirs(os.path.dirname(config.database_path), exist_ok=True)

    fixtures_processed = 0
    rows_inserted = 0
    rows_updated = 0

    with sqlite3.connect(config.database_path) as conn:
        create_table_and_indexes(conn)

        with requests.Session() as session:
            summary = _ingest_single_season(conn, session, config, config.season, from_date, to_date)
            fixtures_processed += summary["fixtures_processed"]
            rows_inserted += summary["rows_inserted"]
            rows_updated += summary["rows_updated"]

        conn.commit()

    return {
        "fixtures_processed": fixtures_processed,
        "rows_inserted": rows_inserted,
        "rows_updated": rows_updated,
    }


def ingest_multi_season(
    config: Config,
    seasons: List[int],
) -> Dict[str, Any]:
    """Ingest full seasons (no date window — fetches all fixtures per season).

    Each season is one API call. Returns per-season and aggregate summaries.
    """
    if config.database_path != ":memory:":
        os.makedirs(os.path.dirname(config.database_path), exist_ok=True)

    total_processed = 0
    total_inserted = 0
    total_updated = 0
    per_season: Dict[int, Dict[str, int]] = {}

    with sqlite3.connect(config.database_path) as conn:
        create_table_and_indexes(conn)

        with requests.Session() as session:
            for idx, season in enumerate(seasons):
                if idx > 0:
                    time.sleep(API_CALL_DELAY_SECONDS)
                # Use a wide date window to capture the full season.
                # API-Football returns all fixtures for the league+season combo.
                payload = fetch_json(
                    session=session,
                    base_url=config.base_url,
                    api_key=config.api_key,
                    endpoint="fixtures",
                    params={
                        "league": config.league_id,
                        "season": season,
                    },
                )
                rows = extract_fixture_rows(
                    fixtures_payload=payload,
                    fallback_league_id=config.league_id,
                    fallback_season=season,
                )
                updated_at_utc = utc_now_iso()
                inserted = updated = 0
                for row in rows:
                    result = upsert_fixture_result(conn=conn, row=row, updated_at_utc=updated_at_utc)
                    if result == "inserted":
                        inserted += 1
                    else:
                        updated += 1
                per_season[season] = {
                    "fixtures_processed": len(rows),
                    "rows_inserted": inserted,
                    "rows_updated": updated,
                }
                total_processed += len(rows)
                total_inserted += inserted
                total_updated += updated

        conn.commit()

    return {
        "fixtures_processed": total_processed,
        "rows_inserted": total_inserted,
        "rows_updated": total_updated,
        "per_season": per_season,
    }


def _parse_seasons(raw: str) -> List[int]:
    """Parse comma-separated season years, e.g. '2020,2021,2022'.

    Validates that each token is a 4-digit year in [2000, 2100).
    """
    parts = [p.strip() for p in raw.split(",") if p.strip()]
    if not parts:
        raise ValueError("--seasons value must not be empty")
    seasons: List[int] = []
    for p in parts:
        try:
            year = int(p)
        except ValueError:
            raise ValueError(f"Invalid season token (not an integer): {p!r}")
        if year < 2000 or year >= 2100:
            raise ValueError(f"Season year out of range [2000, 2100): {year}")
        seasons.append(year)
    return seasons


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Ingest fixtures/results from API-Football.")
    parser.add_argument(
        "--seasons",
        default=None,
        help="Comma-separated season years for multi-season bulk ingest (e.g. '2020,2021,2022,2023,2024,2025')",
    )
    parser.add_argument("--league-id", type=int, default=None, help="League ID (overrides LEAGUE_ID env var)")
    args, _ = parser.parse_known_args()

    if args.league_id is not None:
        os.environ["LEAGUE_ID"] = str(args.league_id)
    config = load_config_from_env()

    if args.seasons:
        seasons = _parse_seasons(args.seasons)
        summary = ingest_multi_season(config, seasons)
        print(
            "multi_season_summary "
            f"seasons={len(summary.get('per_season', {}))} "
            f"fixtures_processed={summary['fixtures_processed']} "
            f"rows_inserted={summary['rows_inserted']} "
            f"rows_updated={summary['rows_updated']}"
        )
        for season, detail in sorted(summary.get("per_season", {}).items()):
            print(
                f"  season={season} "
                f"fixtures={detail['fixtures_processed']} "
                f"inserted={detail['rows_inserted']} "
                f"updated={detail['rows_updated']}"
            )
    else:
        summary = ingest(config)
        print(
            "summary "
            f"fixtures_processed={summary['fixtures_processed']} "
            f"rows_inserted={summary['rows_inserted']} "
            f"rows_updated={summary['rows_updated']}"
        )


if __name__ == "__main__":
    main()
