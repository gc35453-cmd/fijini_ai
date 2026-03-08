from __future__ import annotations

import sqlite3
from typing import Any, Dict, List, Optional, Sequence, Tuple

from backend.ml.b2.dataset import FixtureRow, load_ft_fixture_rows  # shared data-loading
from backend.ml.b3.constants import (
    DEFAULT_WINDOWS,
    FEATURE_NAMES,
    SCHEMA_VERSION,
    SUPPORTED_LEAGUE_IDS,
    TRAINING_LEAGUE_IDS,
    _DIFF_BASES,
)
from backend.ml.b3.features import (
    H2HFixtureRecord,
    TeamViewMatch,
    build_exp_decay_goal_diff,
    build_h2h_features,
    build_streak_features,
    build_team_stats_window_features,
    build_team_window_features,
    build_venue_form_features,
    compute_days_since_last_match,
    kickoff_to_utc_z,
    normalize_team_name,
    parse_kickoff_utc,
)


# ---------------------------------------------------------------------------
# Label functions (same logic as b2).
# ---------------------------------------------------------------------------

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


# ---------------------------------------------------------------------------
# TeamViewMatch construction.
# ---------------------------------------------------------------------------

# Type for optional match statistics keyed by (fixture_id, team_name_normalized).
StatsLookup = Dict[Tuple[int, str], Dict[str, Any]]


def _to_team_view_match(
    row: FixtureRow,
    team_key: str,
    stats_lookup: Optional[StatsLookup] = None,
) -> TeamViewMatch:
    is_home = team_key == row.home_team_key
    if is_home:
        goals_for = int(row.goals_home)
        goals_against = int(row.goals_away)
    else:
        goals_for = int(row.goals_away)
        goals_against = int(row.goals_home)

    # Try to enrich with match statistics.
    stat_kwargs: Dict[str, Any] = {}
    if stats_lookup is not None:
        stats = stats_lookup.get((row.fixture_id, team_key))
        if stats is not None:
            stat_kwargs = {
                "shots_on_goal": stats.get("shots_on_goal"),
                "possession": stats.get("ball_possession"),
                "corner_kicks": stats.get("corner_kicks"),
                "yellow_cards": stats.get("yellow_cards"),
                "total_shots": stats.get("total_shots"),
                "expected_goals": stats.get("expected_goals"),
                "pass_accuracy": stats.get("pass_accuracy"),
            }

    return TeamViewMatch(
        kickoff_utc_dt=row.kickoff_utc_dt,
        goals_for=goals_for,
        goals_against=goals_against,
        is_home=is_home,
        **stat_kwargs,
    )


# ---------------------------------------------------------------------------
# Feature assembly for a single fixture.
# ---------------------------------------------------------------------------

def _build_fixture_features(
    *,
    row: FixtureRow,
    home_history: Sequence[TeamViewMatch],
    away_history: Sequence[TeamViewMatch],
    windows: Tuple[int, ...],
    h2h_history: Optional[Sequence[H2HFixtureRecord]] = None,
    league_avg_goals: Optional[float] = None,
) -> Dict[str, float]:
    """Assemble all B3 features for one fixture given team histories."""
    payload: Dict[str, float] = {
        "league_id": float(row.league_id),
        "season": float(row.season),
    }

    kickoff = row.kickoff_utc_dt

    # Per-window overall form.
    for window in windows:
        home_form = build_team_window_features(home_history, current_kickoff_utc_dt=kickoff, last_n=window)
        away_form = build_team_window_features(away_history, current_kickoff_utc_dt=kickoff, last_n=window)
        for key, val in home_form.items():
            payload[f"home_{key}"] = float(val)
        for key, val in away_form.items():
            payload[f"away_{key}"] = float(val)

    # Days since last match (window-independent).
    payload["home_days_since_last_match"] = compute_days_since_last_match(home_history, current_kickoff_utc_dt=kickoff)
    payload["away_days_since_last_match"] = compute_days_since_last_match(away_history, current_kickoff_utc_dt=kickoff)

    # Venue-specific form (window=5).
    home_venue = build_venue_form_features(home_history, current_kickoff_utc_dt=kickoff, last_n=5, venue_home=True)
    away_venue = build_venue_form_features(away_history, current_kickoff_utc_dt=kickoff, last_n=5, venue_home=False)
    for key, val in home_venue.items():
        payload[f"home_{key}"] = float(val)
    for key, val in away_venue.items():
        payload[f"away_{key}"] = float(val)

    # Streaks.
    home_streaks = build_streak_features(home_history)
    away_streaks = build_streak_features(away_history)
    for key, val in home_streaks.items():
        payload[f"home_{key}"] = float(val)
    for key, val in away_streaks.items():
        payload[f"away_{key}"] = float(val)

    # Exponentially-weighted goal diff.
    payload["home_exp_decay_goal_diff"] = build_exp_decay_goal_diff(home_history)
    payload["away_exp_decay_goal_diff"] = build_exp_decay_goal_diff(away_history)

    # Match statistics (window=5).
    home_stats = build_team_stats_window_features(home_history, last_n=5)
    away_stats = build_team_stats_window_features(away_history, last_n=5)
    for key, val in home_stats.items():
        payload[f"home_{key}"] = float(val)
    for key, val in away_stats.items():
        payload[f"away_{key}"] = float(val)

    # Differentials per window.
    for window in windows:
        for base in _DIFF_BASES:
            home_key = f"home_{base}_last_{window}"
            away_key = f"away_{base}_last_{window}"
            payload[f"diff_{base}_last_{window}"] = payload.get(home_key, 0.0) - payload.get(away_key, 0.0)

    # Head-to-head features.
    if h2h_history is not None:
        h2h = build_h2h_features(
            h2h_history,
            home_team_key=row.home_team_key,
            away_team_key=row.away_team_key,
            current_kickoff_utc_dt=row.kickoff_utc_dt,
        )
        for key, val in h2h.items():
            payload[key] = float(val)

    # League one-hot encoding.
    for lid in SUPPORTED_LEAGUE_IDS:
        payload[f"is_league_{lid}"] = 1.0 if int(row.league_id) == lid else 0.0

    # League-normalized goal features.
    league_avg = league_avg_goals if league_avg_goals else 1.35  # ~2.7 total / 2 teams
    home_goals_for = payload.get("home_avg_goals_for_last_10", 0.0)
    home_goals_against = payload.get("home_avg_goals_against_last_10", 0.0)
    away_goals_for = payload.get("away_avg_goals_for_last_10", 0.0)
    away_goals_against = payload.get("away_avg_goals_against_last_10", 0.0)
    payload["home_goals_for_vs_league_avg"] = home_goals_for - league_avg
    payload["home_goals_against_vs_league_avg"] = home_goals_against - league_avg
    payload["away_goals_for_vs_league_avg"] = away_goals_for - league_avg
    payload["away_goals_against_vs_league_avg"] = away_goals_against - league_avg

    return payload


# ---------------------------------------------------------------------------
# Training dataset builder.
# ---------------------------------------------------------------------------

def _compute_league_avg_goals(
    fixtures: List[FixtureRow],
) -> Dict[int, float]:
    """Compute average goals per team per league (rolling, all historical data)."""
    league_goals: Dict[int, List[float]] = {}
    for row in fixtures:
        lid = int(row.league_id)
        total = int(row.goals_home) + int(row.goals_away)
        league_goals.setdefault(lid, []).append(total / 2.0)
    return {lid: sum(g) / len(g) if g else 1.35 for lid, g in league_goals.items()}


def build_feature_rows(
    fixtures: List[FixtureRow],
    *,
    windows: Tuple[int, ...] = DEFAULT_WINDOWS,
    stats_lookup: Optional[StatsLookup] = None,
) -> List[Dict[str, Any]]:
    """Build feature rows for all fixtures (chronological, no data leakage)."""
    team_histories: Dict[str, List[TeamViewMatch]] = {}
    h2h_records: List[H2HFixtureRecord] = []
    out: List[Dict[str, Any]] = []

    # Pre-compute league average goals for normalization.
    league_avg_goals = _compute_league_avg_goals(fixtures)

    for row in fixtures:
        home_history = team_histories.get(row.home_team_key, [])
        away_history = team_histories.get(row.away_team_key, [])

        payload = _build_fixture_features(
            row=row,
            home_history=home_history,
            away_history=away_history,
            windows=windows,
            h2h_history=h2h_records,
            league_avg_goals=league_avg_goals.get(int(row.league_id), 1.35),
        )

        # Metadata + labels.
        payload["fixture_id"] = row.fixture_id
        payload["kickoff_utc"] = row.kickoff_utc
        payload["kickoff_utc_dt"] = row.kickoff_utc_dt
        payload["label_market_1"] = _label_market_1(row.goals_home, row.goals_away)
        payload["label_market_5"] = _label_market_5(row.goals_home, row.goals_away)
        payload["label_market_8"] = _label_market_8(row.goals_home, row.goals_away)

        # Ensure all contractual features exist and are float.
        for feature_name in FEATURE_NAMES:
            payload[feature_name] = float(payload.get(feature_name, 0.0))

        out.append(payload)

        # Update histories AFTER feature computation (prevents data leakage).
        team_histories.setdefault(row.home_team_key, []).append(
            _to_team_view_match(row, row.home_team_key, stats_lookup)
        )
        team_histories.setdefault(row.away_team_key, []).append(
            _to_team_view_match(row, row.away_team_key, stats_lookup)
        )

        # Accumulate H2H record for subsequent fixtures.
        h2h_records.append(H2HFixtureRecord(
            home_team_key=row.home_team_key,
            away_team_key=row.away_team_key,
            goals_home=int(row.goals_home),
            goals_away=int(row.goals_away),
            kickoff_utc_dt=row.kickoff_utc_dt,
        ))

    return out


def build_b3_feature_dataset(
    conn: sqlite3.Connection,
    *,
    windows: Tuple[int, ...] = DEFAULT_WINDOWS,
    league_id: Optional[int] = None,
    season: Optional[int] = None,
    stats_lookup: Optional[StatsLookup] = None,
    training_league_ids: Optional[Tuple[int, ...]] = None,
) -> Dict[str, Any]:
    """High-level entry point: load fixtures, build features, return dataset dict.

    When ``training_league_ids`` is provided and no explicit ``league_id`` filter
    is set, only fixtures from those leagues are included in the dataset.
    """
    loaded = load_ft_fixture_rows(conn, league_id=league_id, season=season)
    fixtures = loaded["fixtures"]
    # Filter to training leagues when no explicit league_id and filter is provided.
    if league_id is None and training_league_ids is not None:
        fixtures = [f for f in fixtures if int(f.league_id) in training_league_ids]
    rows = build_feature_rows(fixtures, windows=windows, stats_lookup=stats_lookup)
    return {
        "schema_version": SCHEMA_VERSION,
        "feature_names": list(FEATURE_NAMES),
        "rows": rows,
        "total_candidate_rows": int(loaded["total_candidate_rows"]),
        "used_rows": len(rows),
        "excluded_kickoff_null_count": int(loaded["excluded_kickoff_null_count"]),
        "excluded_kickoff_unparsable_count": int(loaded["excluded_kickoff_unparsable_count"]),
    }


# ---------------------------------------------------------------------------
# Runtime feature vector (single fixture, for inference).
# ---------------------------------------------------------------------------

def _load_stats_lookup_from_db(conn: sqlite3.Connection) -> StatsLookup:
    """Load all fixture statistics into a lookup dict. Returns empty dict if table missing."""
    prev_factory = conn.row_factory
    try:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT fixture_id, team_name, shots_on_goal, total_shots, ball_possession, "
            "corner_kicks, yellow_cards, expected_goals, pass_accuracy "
            "FROM fixture_statistics"
        ).fetchall()
    except sqlite3.OperationalError:
        return {}
    finally:
        conn.row_factory = prev_factory

    lookup: StatsLookup = {}
    for row in rows:
        team_key = normalize_team_name(row["team_name"])
        lookup[(int(row["fixture_id"]), team_key)] = dict(row)
    return lookup


def build_runtime_feature_vector(
    conn: sqlite3.Connection,
    *,
    fixture_id: int,
    windows: Tuple[int, ...] = DEFAULT_WINDOWS,
) -> Optional[Dict[str, float]]:
    """Build the B3 feature vector for a single fixture at inference time."""
    prev_factory = conn.row_factory
    try:
        conn.row_factory = sqlite3.Row
        target_row = conn.execute(
            "SELECT fixture_id, league_id, season, kickoff_utc, home_team, away_team "
            "FROM fixtures_results WHERE fixture_id = ? LIMIT 1",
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
    finally:
        conn.row_factory = prev_factory

    # Load fixtures for this league only (avoid cross-league data contamination).
    loaded = load_ft_fixture_rows(conn, league_id=int(league_id))
    fixtures: List[FixtureRow] = loaded["fixtures"]
    stats_lookup = _load_stats_lookup_from_db(conn)
    league_avg_goals = _compute_league_avg_goals(fixtures)

    # Build team histories and H2H records up to (but excluding) the target fixture.
    team_histories: Dict[str, List[TeamViewMatch]] = {}
    h2h_records: List[H2HFixtureRecord] = []
    target_sort_key = (kickoff_utc_dt, int(fixture_id))
    for fixture in fixtures:
        sort_key = (fixture.kickoff_utc_dt, int(fixture.fixture_id))
        if sort_key >= target_sort_key:
            break
        team_histories.setdefault(fixture.home_team_key, []).append(
            _to_team_view_match(fixture, fixture.home_team_key, stats_lookup)
        )
        team_histories.setdefault(fixture.away_team_key, []).append(
            _to_team_view_match(fixture, fixture.away_team_key, stats_lookup)
        )
        h2h_records.append(H2HFixtureRecord(
            home_team_key=fixture.home_team_key,
            away_team_key=fixture.away_team_key,
            goals_home=int(fixture.goals_home),
            goals_away=int(fixture.goals_away),
            kickoff_utc_dt=fixture.kickoff_utc_dt,
        ))

    home_history = team_histories.get(home_team_key, [])
    away_history = team_histories.get(away_team_key, [])

    # Build a synthetic FixtureRow for the target (goals don't matter for features).
    target_fixture = FixtureRow(
        fixture_id=int(fixture_id),
        league_id=int(league_id),
        season=int(season),
        kickoff_utc=kickoff_to_utc_z(kickoff_utc_dt),
        kickoff_utc_dt=kickoff_utc_dt,
        home_team_key=home_team_key,
        away_team_key=away_team_key,
        goals_home=0,
        goals_away=0,
    )

    payload = _build_fixture_features(
        row=target_fixture,
        home_history=home_history,
        away_history=away_history,
        windows=windows,
        h2h_history=h2h_records,
        league_avg_goals=league_avg_goals.get(int(league_id), 1.35),
    )

    # Ensure all contractual features exist and are float (match training default of 0.0).
    for feature_name in FEATURE_NAMES:
        payload[feature_name] = float(payload.get(feature_name, 0.0))

    return payload
