from __future__ import annotations

import os
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

import requests

BASE_URL = "https://v3.football.api-sports.io"
REQUEST_TIMEOUT_SECONDS = 15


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
    api_key = env.get("API_FOOTBALL_KEY", "").strip()
    if not api_key:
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
            updated_at_utc TEXT NOT NULL
        )
        """
    )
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
    url = f"{base_url.rstrip('/')}/{endpoint.lstrip('/')}"
    response = session.get(
        url,
        headers={"x-apisports-key": api_key},
        params=dict(params),
        timeout=REQUEST_TIMEOUT_SECONDS,
    )
    response.raise_for_status()
    payload: Dict[str, Any] = response.json()
    return payload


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
    home_team = str((teams_block.get("home") or {}).get("name") or "").strip()
    away_team = str((teams_block.get("away") or {}).get("name") or "").strip()
    status = str((fixture_block.get("status") or {}).get("short") or "").strip()

    if fixture_id is None or not kickoff_utc or not home_team or not away_team or not status:
        return None

    league_id = parse_int(league_block.get("id")) or fallback_league_id
    season = parse_int(league_block.get("season")) or fallback_season

    if status == "FT":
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


def upsert_fixture_result(
    conn: sqlite3.Connection,
    row: Mapping[str, Any],
    updated_at_utc: str,
) -> str:
    fixture_id = row["fixture_id"]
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
            updated_at_utc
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
            :updated_at_utc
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
            updated_at_utc = excluded.updated_at_utc
        """,
        payload,
    )

    if existing:
        return "updated"
    return "inserted"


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
            payload = fetch_json(
                session=session,
                base_url=config.base_url,
                api_key=config.api_key,
                endpoint="fixtures",
                params={
                    "league": config.league_id,
                    "season": config.season,
                    "from": from_date,
                    "to": to_date,
                },
            )

        rows = extract_fixture_rows(
            fixtures_payload=payload,
            fallback_league_id=config.league_id,
            fallback_season=config.season,
        )
        updated_at_utc = utc_now_iso()
        for row in rows:
            result = upsert_fixture_result(conn=conn, row=row, updated_at_utc=updated_at_utc)
            if result == "inserted":
                rows_inserted += 1
            else:
                rows_updated += 1
            fixtures_processed += 1

        conn.commit()

    return {
        "fixtures_processed": fixtures_processed,
        "rows_inserted": rows_inserted,
        "rows_updated": rows_updated,
    }


def main() -> None:
    config = load_config_from_env()
    summary = ingest(config)
    print(
        "summary "
        f"fixtures_processed={summary['fixtures_processed']} "
        f"rows_inserted={summary['rows_inserted']} "
        f"rows_updated={summary['rows_updated']}"
    )


if __name__ == "__main__":
    main()
