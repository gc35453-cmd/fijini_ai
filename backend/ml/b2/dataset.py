from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, List, Optional

from backend.ml.b2.constants import DEFAULT_LAST_N, FEATURE_NAMES, SCHEMA_VERSION
from backend.ml.b2.features import (
    TeamViewMatch,
    build_team_window_features,
    kickoff_to_utc_z,
    normalize_team_name,
    parse_kickoff_utc,
)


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


def _label_market_1(goals_home: int, goals_away: int) -> str:
    if goals_home > goals_away:
        return "home"
    if goals_home == goals_away:
        return "draw"
    return "away"


def _label_market_5(goals_home: int, goals_away: int) -> str:
    return "over" if (int(goals_home) + int(goals_away)) >= 3 else "under"


def _label_market_8(goals_home: int, goals_away: int) -> str:
    return "yes" if int(goals_home) > 0 and int(goals_away) > 0 else "no"


def _to_team_view_match(row: FixtureRow, team_key: str) -> TeamViewMatch:
    if team_key == row.home_team_key:
        goals_for = int(row.goals_home)
        goals_against = int(row.goals_away)
    else:
        goals_for = int(row.goals_away)
        goals_against = int(row.goals_home)
    return TeamViewMatch(
        kickoff_utc_dt=row.kickoff_utc_dt,
        goals_for=goals_for,
        goals_against=goals_against,
    )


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


def build_feature_rows(fixtures: List[FixtureRow], *, last_n: int = DEFAULT_LAST_N) -> List[Dict[str, Any]]:
    team_histories: Dict[str, List[TeamViewMatch]] = {}
    out: List[Dict[str, Any]] = []

    for row in fixtures:
        home_history = team_histories.get(row.home_team_key, [])
        away_history = team_histories.get(row.away_team_key, [])

        home_stats = build_team_window_features(
            home_history,
            current_kickoff_utc_dt=row.kickoff_utc_dt,
            last_n=int(last_n),
        )
        away_stats = build_team_window_features(
            away_history,
            current_kickoff_utc_dt=row.kickoff_utc_dt,
            last_n=int(last_n),
        )

        payload: Dict[str, Any] = {
            "fixture_id": row.fixture_id,
            "kickoff_utc": row.kickoff_utc,
            "kickoff_utc_dt": row.kickoff_utc_dt,
            "league_id": float(row.league_id),
            "season": float(row.season),
            "label_market_1": _label_market_1(row.goals_home, row.goals_away),
            "label_market_5": _label_market_5(row.goals_home, row.goals_away),
            "label_market_8": _label_market_8(row.goals_home, row.goals_away),
        }

        for name, value in home_stats.items():
            payload[f"home_{name}"] = float(value)
        for name, value in away_stats.items():
            payload[f"away_{name}"] = float(value)

        payload["diff_points_per_game_last_n"] = payload["home_points_per_game_last_n"] - payload["away_points_per_game_last_n"]
        payload["diff_goal_diff_last_n"] = payload["home_goal_diff_last_n"] - payload["away_goal_diff_last_n"]
        payload["diff_over25_rate_last_n"] = payload["home_over25_rate_last_n"] - payload["away_over25_rate_last_n"]
        payload["diff_btts_rate_last_n"] = payload["home_btts_rate_last_n"] - payload["away_btts_rate_last_n"]

        for feature_name in FEATURE_NAMES:
            payload[feature_name] = float(payload[feature_name])

        out.append(payload)

        team_histories.setdefault(row.home_team_key, []).append(_to_team_view_match(row, row.home_team_key))
        team_histories.setdefault(row.away_team_key, []).append(_to_team_view_match(row, row.away_team_key))

    return out


def build_b2_feature_dataset(
    conn: sqlite3.Connection,
    *,
    last_n: int = DEFAULT_LAST_N,
    league_id: Optional[int] = None,
    season: Optional[int] = None,
) -> Dict[str, Any]:
    loaded = load_ft_fixture_rows(
        conn,
        league_id=league_id,
        season=season,
    )
    fixtures = loaded["fixtures"]
    rows = build_feature_rows(fixtures, last_n=int(last_n))
    return {
        "schema_version": SCHEMA_VERSION,
        "feature_names": list(FEATURE_NAMES),
        "rows": rows,
        "total_candidate_rows": int(loaded["total_candidate_rows"]),
        "used_rows": len(rows),
        "excluded_kickoff_null_count": int(loaded["excluded_kickoff_null_count"]),
        "excluded_kickoff_unparsable_count": int(loaded["excluded_kickoff_unparsable_count"]),
    }


def build_runtime_feature_vector(
    conn: sqlite3.Connection,
    *,
    fixture_id: int,
    last_n: int = DEFAULT_LAST_N,
) -> Optional[Dict[str, float]]:
    conn.row_factory = sqlite3.Row
    target_row = conn.execute(
        """
        SELECT
            fixture_id,
            league_id,
            season,
            kickoff_utc,
            home_team,
            away_team
        FROM fixtures_results
        WHERE fixture_id = ?
        LIMIT 1
        """,
        (int(fixture_id),),
    ).fetchone()
    if target_row is None:
        return None

    kickoff_utc_dt = parse_kickoff_utc(target_row["kickoff_utc"])
    if kickoff_utc_dt is None:
        return None

    try:
        league_id = float(target_row["league_id"])
        season = float(target_row["season"])
    except (TypeError, ValueError):
        return None

    home_team_key = normalize_team_name(target_row["home_team"])
    away_team_key = normalize_team_name(target_row["away_team"])
    if not home_team_key or not away_team_key:
        return None

    loaded = load_ft_fixture_rows(conn)
    fixtures: List[FixtureRow] = loaded["fixtures"]

    team_histories: Dict[str, List[TeamViewMatch]] = {}
    target_sort_key = (kickoff_utc_dt, int(fixture_id))
    for fixture in fixtures:
        sort_key = (fixture.kickoff_utc_dt, int(fixture.fixture_id))
        if sort_key >= target_sort_key:
            break
        team_histories.setdefault(fixture.home_team_key, []).append(_to_team_view_match(fixture, fixture.home_team_key))
        team_histories.setdefault(fixture.away_team_key, []).append(_to_team_view_match(fixture, fixture.away_team_key))

    home_history = team_histories.get(home_team_key, [])
    away_history = team_histories.get(away_team_key, [])
    home_stats = build_team_window_features(
        home_history,
        current_kickoff_utc_dt=kickoff_utc_dt,
        last_n=int(last_n),
    )
    away_stats = build_team_window_features(
        away_history,
        current_kickoff_utc_dt=kickoff_utc_dt,
        last_n=int(last_n),
    )

    payload: Dict[str, float] = {
        "league_id": league_id,
        "season": season,
    }
    for name, value in home_stats.items():
        payload[f"home_{name}"] = float(value)
    for name, value in away_stats.items():
        payload[f"away_{name}"] = float(value)
    payload["diff_points_per_game_last_n"] = payload["home_points_per_game_last_n"] - payload["away_points_per_game_last_n"]
    payload["diff_goal_diff_last_n"] = payload["home_goal_diff_last_n"] - payload["away_goal_diff_last_n"]
    payload["diff_over25_rate_last_n"] = payload["home_over25_rate_last_n"] - payload["away_over25_rate_last_n"]
    payload["diff_btts_rate_last_n"] = payload["home_btts_rate_last_n"] - payload["away_btts_rate_last_n"]

    for feature_name in FEATURE_NAMES:
        if feature_name not in payload:
            return None
        payload[feature_name] = float(payload[feature_name])

    return payload
