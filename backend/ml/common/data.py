from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional


@dataclass(frozen=True)
class FixtureRow:
    fixture_id: int
    league_id: int
    season: int
    kickoff_utc: str
    kickoff_utc_dt: datetime
    home_team_key: str
    away_team_key: str
    goals_home: int
    goals_away: int


def normalize_team_name(value: Any) -> str:
    return " ".join(str(value or "").strip().lower().split())


def parse_kickoff_utc(value: Any) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def kickoff_to_utc_z(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def format_utc_z(dt: datetime) -> str:
    if not isinstance(dt, datetime):
        raise TypeError(f"format_utc_z expects datetime, got {type(dt).__name__}")
    if dt.tzinfo is None:
        dt_utc = dt.replace(tzinfo=timezone.utc)
    else:
        dt_utc = dt.astimezone(timezone.utc)
    return dt_utc.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def normalize_iso_kickoff_to_utc_z(value: Any) -> Optional[str]:
    parsed = parse_kickoff_utc(value)
    if parsed is None:
        return None
    return format_utc_z(parsed)


def load_ft_fixture_rows(
    conn: sqlite3.Connection,
    *,
    league_id: Optional[int] = None,
    season: Optional[int] = None,
    max_season: Optional[int] = None,
) -> Dict[str, Any]:
    conn.row_factory = sqlite3.Row
    where = [
        "UPPER(COALESCE(status, '')) = 'FT'",
        "goals_home IS NOT NULL",
        "goals_away IS NOT NULL",
    ]
    params: List[Any] = []
    if league_id is not None:
        where.append("league_id = ?")
        params.append(int(league_id))
    if season is not None:
        where.append("season = ?")
        params.append(int(season))
    if max_season is not None:
        where.append("season <= ?")
        params.append(int(max_season))

    query = f"""
        SELECT
            fixture_id,
            league_id,
            season,
            kickoff_utc,
            home_team,
            away_team,
            goals_home,
            goals_away
        FROM fixtures_results
        WHERE {' AND '.join(where)}
        ORDER BY fixture_id ASC
    """

    rows = conn.execute(query, params).fetchall()
    excluded_kickoff_null_count = 0
    excluded_kickoff_unparsable_count = 0
    fixtures: List[FixtureRow] = []

    for row in rows:
        kickoff_raw = row["kickoff_utc"]
        if kickoff_raw is None or not str(kickoff_raw).strip():
            excluded_kickoff_null_count += 1
            continue

        kickoff_utc_dt = parse_kickoff_utc(kickoff_raw)
        if kickoff_utc_dt is None:
            excluded_kickoff_unparsable_count += 1
            continue

        fixtures.append(
            FixtureRow(
                fixture_id=int(row["fixture_id"]),
                league_id=int(row["league_id"]),
                season=int(row["season"]),
                kickoff_utc=kickoff_to_utc_z(kickoff_utc_dt),
                kickoff_utc_dt=kickoff_utc_dt,
                home_team_key=normalize_team_name(row["home_team"]),
                away_team_key=normalize_team_name(row["away_team"]),
                goals_home=int(row["goals_home"]),
                goals_away=int(row["goals_away"]),
            )
        )

    fixtures.sort(key=lambda item: (item.kickoff_utc_dt, item.fixture_id))
    return {
        "fixtures": fixtures,
        "total_candidate_rows": len(rows),
        "excluded_kickoff_null_count": excluded_kickoff_null_count,
        "excluded_kickoff_unparsable_count": excluded_kickoff_unparsable_count,
    }
