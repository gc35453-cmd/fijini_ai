from __future__ import annotations

import sqlite3
from typing import Any, Dict, List, Optional, Sequence, Tuple

from backend.ml.b2.dataset import FixtureRow, load_ft_fixture_rows  # shared data-loading
from backend.ml.b3.constants import (
    DEFAULT_WINDOWS,
    FEATURE_NAMES,
    MARKET_45_ANCHOR_LINE,
    MARKET_5_LINES,
    MARKET_80_ANCHOR_LINE,
    SCHEMA_VERSION,
    SUPPORTED_LEAGUE_IDS,
    TRAINING_LEAGUE_IDS,
    _DIFF_BASES,
)
from backend.ml.b3.elo import (
    EloSnapshot,
    build_elo_features,
    compute_elo_state,
    resolve_runtime_elo_snapshot,
)
from backend.ml.b3.features import (
    H2HFixtureRecord,
    TeamViewMatch,
    build_corner_card_features,
    build_exp_decay_goal_diff,
    build_h2h_features,
    build_streak_features,
    build_team_stats_window_features,
    build_team_window_features,
    build_venue_form_features,
    compute_days_since_last_match,
    compute_matches_last_n_days,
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


def _label_market_5_line(goals_home: int, goals_away: int, line: float) -> str:
    """Over/Under for a given goal line (e.g., 1.5, 2.5, 3.5)."""
    total = int(goals_home) + int(goals_away)
    return "over" if total > line else "under"


def _label_market_8(goals_home: int, goals_away: int) -> str:
    return "yes" if int(goals_home) > 0 and int(goals_away) > 0 else "no"


def _label_market_45(
    fixture_id: int,
    stats_lookup: Optional["StatsLookup"],
    home_team_key: str,
    away_team_key: str,
    anchor_line: float = MARKET_45_ANCHOR_LINE,
) -> Optional[str]:
    """Over/under total corners. Returns None if stats unavailable."""
    if stats_lookup is None:
        return None
    home_stats = stats_lookup.get((fixture_id, home_team_key))
    away_stats = stats_lookup.get((fixture_id, away_team_key))
    if home_stats is None or away_stats is None:
        return None
    home_corners = home_stats.get("corner_kicks")
    away_corners = away_stats.get("corner_kicks")
    if home_corners is None or away_corners is None:
        return None
    total = int(home_corners) + int(away_corners)
    return "over" if total > anchor_line else "under"


def _label_market_80(
    fixture_id: int,
    stats_lookup: Optional["StatsLookup"],
    home_team_key: str,
    away_team_key: str,
    anchor_line: float = MARKET_80_ANCHOR_LINE,
) -> Optional[str]:
    """Over/under total yellow cards (excluding red). Returns None if stats unavailable."""
    if stats_lookup is None:
        return None
    home_stats = stats_lookup.get((fixture_id, home_team_key))
    away_stats = stats_lookup.get((fixture_id, away_team_key))
    if home_stats is None or away_stats is None:
        return None
    home_cards = home_stats.get("yellow_cards")
    away_cards = away_stats.get("yellow_cards")
    if home_cards is None or away_cards is None:
        return None
    total = int(home_cards) + int(away_cards)
    return "over" if total > anchor_line else "under"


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
        # Opponent stats for conceded/dominance features.
        opp_key = row.away_team_key if is_home else row.home_team_key
        opp_stats = stats_lookup.get((row.fixture_id, opp_key))
        if opp_stats is not None:
            stat_kwargs["opp_corner_kicks"] = opp_stats.get("corner_kicks")
            stat_kwargs["opp_yellow_cards"] = opp_stats.get("yellow_cards")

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
    referee_profiles: Optional[Dict[str, Dict[str, float]]] = None,
    referee_name: Optional[str] = None,
    elo_snapshot: Optional[EloSnapshot] = None,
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

    # Fixture congestion (matches in last 14 days).
    payload["home_matches_last_14d"] = compute_matches_last_n_days(home_history, current_kickoff_utc_dt=kickoff, days=14)
    payload["away_matches_last_14d"] = compute_matches_last_n_days(away_history, current_kickoff_utc_dt=kickoff, days=14)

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

    # Corner/card-specific features (window=5).
    home_cc = build_corner_card_features(home_history, last_n=5)
    away_cc = build_corner_card_features(away_history, last_n=5)
    for key, val in home_cc.items():
        payload[f"home_{key}"] = float(val)
    for key, val in away_cc.items():
        payload[f"away_{key}"] = float(val)

    # Corner/card differentials.
    payload["diff_avg_corners_last_5"] = payload.get("home_avg_corners_last_5", 0.0) - payload.get("away_avg_corners_last_5", 0.0)
    payload["diff_avg_yellow_cards_last_5"] = payload.get("home_avg_yellow_cards_last_5", 0.0) - payload.get("away_avg_yellow_cards_last_5", 0.0)
    payload["diff_avg_corners_conceded_last_5"] = payload.get("home_avg_corners_conceded_last_5", 0.0) - payload.get("away_avg_corners_conceded_last_5", 0.0)
    payload["diff_avg_cards_conceded_last_5"] = payload.get("home_avg_cards_conceded_last_5", 0.0) - payload.get("away_avg_cards_conceded_last_5", 0.0)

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

    # Referee profile features.
    if referee_profiles and referee_name:
        profile = referee_profiles.get(referee_name, {})
        payload["referee_avg_yellow_cards"] = profile.get("avg_yellow_cards", 0.0)
        payload["referee_avg_fouls"] = profile.get("avg_fouls", 0.0)

    # ELO rating features.
    if elo_snapshot is not None:
        for k, v in build_elo_features(elo_snapshot).items():
            payload[k] = v

    return payload


# ---------------------------------------------------------------------------
# Training dataset builder.
# ---------------------------------------------------------------------------

def _compute_league_avg_goals(
    fixtures: List[FixtureRow],
) -> Dict[int, float]:
    """Compute average goals per team per league (all data — used at inference time)."""
    league_goals: Dict[int, List[float]] = {}
    for row in fixtures:
        lid = int(row.league_id)
        total = int(row.goals_home) + int(row.goals_away)
        league_goals.setdefault(lid, []).append(total / 2.0)
    return {lid: sum(g) / len(g) if g else 1.35 for lid, g in league_goals.items()}


class _IncrementalLeagueAvg:
    """Running league-average goals per team, updated fixture-by-fixture.

    Used during training to prevent temporal leakage: the average for fixture N
    only includes fixtures 1..N-1.
    """

    def __init__(self) -> None:
        self._sums: Dict[int, float] = {}
        self._counts: Dict[int, int] = {}

    def get(self, league_id: int) -> float:
        """Return current average for the league, or 1.35 default."""
        n = self._counts.get(league_id, 0)
        if n == 0:
            return 1.35
        return self._sums[league_id] / n

    def update(self, row: "FixtureRow") -> None:
        """Incorporate a fixture's goals into the running average."""
        lid = int(row.league_id)
        total = int(row.goals_home) + int(row.goals_away)
        self._sums[lid] = self._sums.get(lid, 0.0) + total / 2.0
        self._counts[lid] = self._counts.get(lid, 0) + 1


def _build_referee_profiles(
    conn: sqlite3.Connection,
    max_kickoff_utc: Optional[str] = None,
) -> Dict[str, Dict[str, float]]:
    """Aggregate referee avg yellow cards and avg fouls from historical data.

    Joins fixtures_results (for referee_name) with fixture_statistics
    (for yellow_cards and fouls per match).

    When ``max_kickoff_utc`` is provided, only fixtures with
    ``kickoff_utc < max_kickoff_utc`` are included — used during training
    to prevent temporal leakage.
    """
    time_filter = ""
    params: list = []
    if max_kickoff_utc is not None:
        time_filter = "AND fr.kickoff_utc < ?"
        params.append(max_kickoff_utc)
    query = f"""
        SELECT
            fr.referee_name,
            AVG(CAST(COALESCE(fs.yellow_cards, 0) AS REAL)) AS avg_yellow_cards,
            AVG(CAST(COALESCE(fs.fouls, 0) AS REAL)) AS avg_fouls
        FROM fixtures_results fr
        JOIN fixture_statistics fs ON fs.fixture_id = fr.fixture_id
        WHERE fr.referee_name IS NOT NULL
          AND fr.referee_name != ''
          AND UPPER(fr.status) = 'FT'
          {time_filter}
        GROUP BY fr.referee_name
        HAVING COUNT(DISTINCT fr.fixture_id) >= 3
    """
    profiles: Dict[str, Dict[str, float]] = {}
    try:
        rows = conn.execute(query, params).fetchall()
        for row in rows:
            name = row[0]
            # Sum both teams' stats per match → per-match totals are 2× per-team avg.
            profiles[name] = {
                "avg_yellow_cards": float(row[1]) * 2.0,
                "avg_fouls": float(row[2]) * 2.0,
            }
    except sqlite3.OperationalError:
        pass  # fixture_statistics or referee_name column may not exist yet.
    return profiles


def _load_fixture_referee_map(conn: sqlite3.Connection) -> Dict[int, str]:
    """Map fixture_id → referee_name from fixtures_results."""
    mapping: Dict[int, str] = {}
    try:
        rows = conn.execute(
            "SELECT fixture_id, referee_name FROM fixtures_results "
            "WHERE referee_name IS NOT NULL AND referee_name != ''"
        ).fetchall()
        for row in rows:
            mapping[int(row[0])] = row[1]
    except sqlite3.OperationalError:
        pass
    return mapping


def build_feature_rows(
    fixtures: List[FixtureRow],
    *,
    windows: Tuple[int, ...] = DEFAULT_WINDOWS,
    stats_lookup: Optional[StatsLookup] = None,
    referee_profiles: Optional[Dict[str, Dict[str, float]]] = None,
    fixture_referee_map: Optional[Dict[int, str]] = None,
    use_incremental_league_avg: bool = False,
    elo_snapshots: Optional[Dict[int, EloSnapshot]] = None,
) -> List[Dict[str, Any]]:
    """Build feature rows for all fixtures (chronological, no data leakage).

    When ``use_incremental_league_avg`` is True (training mode), league average
    goals are computed incrementally: each fixture only sees averages from
    fixtures processed *before* it.  When False (inference/runtime), a single
    pre-computed average over all fixtures is used.
    """
    team_histories: Dict[str, List[TeamViewMatch]] = {}
    h2h_records: List[H2HFixtureRecord] = []
    out: List[Dict[str, Any]] = []

    # League average goals: incremental for training, pre-computed for inference.
    if use_incremental_league_avg:
        inc_league_avg = _IncrementalLeagueAvg()
        league_avg_goals_static = None
    else:
        inc_league_avg = None
        league_avg_goals_static = _compute_league_avg_goals(fixtures)

    for row in fixtures:
        home_history = team_histories.get(row.home_team_key, [])
        away_history = team_histories.get(row.away_team_key, [])

        # Get league avg: incremental (training) or static (inference).
        if inc_league_avg is not None:
            current_league_avg = inc_league_avg.get(int(row.league_id))
        else:
            current_league_avg = league_avg_goals_static.get(int(row.league_id), 1.35)  # type: ignore[union-attr]

        ref_name = fixture_referee_map.get(row.fixture_id) if fixture_referee_map else None
        elo_snap = elo_snapshots.get(row.fixture_id) if elo_snapshots else None
        payload = _build_fixture_features(
            row=row,
            home_history=home_history,
            away_history=away_history,
            windows=windows,
            h2h_history=h2h_records,
            league_avg_goals=current_league_avg,
            referee_profiles=referee_profiles,
            referee_name=ref_name,
            elo_snapshot=elo_snap,
        )

        # Metadata + labels.
        payload["fixture_id"] = row.fixture_id
        payload["kickoff_utc"] = row.kickoff_utc
        payload["kickoff_utc_dt"] = row.kickoff_utc_dt
        payload["label_market_1"] = _label_market_1(row.goals_home, row.goals_away)
        payload["label_market_5"] = _label_market_5(row.goals_home, row.goals_away)
        # Per-line M5 labels for O/U 1.5 and 3.5 models.
        for line in MARKET_5_LINES:
            label_key = f"label_market_5_line_{str(line).replace('.', '')}"
            payload[label_key] = _label_market_5_line(row.goals_home, row.goals_away, line)
        payload["label_market_8"] = _label_market_8(row.goals_home, row.goals_away)
        payload["label_market_45"] = _label_market_45(
            row.fixture_id, stats_lookup, row.home_team_key, row.away_team_key,
        )
        payload["label_market_80"] = _label_market_80(
            row.fixture_id, stats_lookup, row.home_team_key, row.away_team_key,
        )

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

        # Update incremental league average AFTER feature computation.
        if inc_league_avg is not None:
            inc_league_avg.update(row)

    return out


def build_b3_feature_dataset(
    conn: sqlite3.Connection,
    *,
    windows: Tuple[int, ...] = DEFAULT_WINDOWS,
    league_id: Optional[int] = None,
    season: Optional[int] = None,
    max_season: Optional[int] = None,
    stats_lookup: Optional[StatsLookup] = None,
    training_league_ids: Optional[Tuple[int, ...]] = None,
) -> Dict[str, Any]:
    """High-level entry point: load fixtures, build features, return dataset dict.

    When ``training_league_ids`` is provided and no explicit ``league_id`` filter
    is set, only fixtures from those leagues are included in the dataset.
    """
    loaded = load_ft_fixture_rows(conn, league_id=league_id, season=season, max_season=max_season)
    fixtures = loaded["fixtures"]
    # Filter to training leagues when no explicit league_id and filter is provided.
    if league_id is None and training_league_ids is not None:
        fixtures = [f for f in fixtures if int(f.league_id) in training_league_ids]
    # Temporal filtering: compute referee profiles only from data strictly
    # before the training window's end (prevents future leakage).
    # For max_season training, use the last fixture's kickoff as the boundary.
    max_kickoff: Optional[str] = None
    if max_season is not None and fixtures:
        # Fixtures are sorted chronologically; last one defines the boundary.
        max_kickoff = fixtures[-1].kickoff_utc
    referee_profiles = _build_referee_profiles(conn, max_kickoff_utc=max_kickoff)
    fixture_referee_map = _load_fixture_referee_map(conn)
    elo_state = compute_elo_state(fixtures)
    rows = build_feature_rows(
        fixtures, windows=windows, stats_lookup=stats_lookup,
        referee_profiles=referee_profiles, fixture_referee_map=fixture_referee_map,
        use_incremental_league_avg=True,
        elo_snapshots=elo_state.snapshots,
    )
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
    elo_state = compute_elo_state(fixtures)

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

    referee_profiles = _build_referee_profiles(conn)
    fixture_referee_map = _load_fixture_referee_map(conn)
    ref_name = fixture_referee_map.get(int(fixture_id))

    elo_snap = resolve_runtime_elo_snapshot(
        elo_state,
        fixture_id=int(fixture_id),
        league_id=int(league_id),
        home_team_key=home_team_key,
        away_team_key=away_team_key,
        season=int(season),
    )

    payload = _build_fixture_features(
        row=target_fixture,
        home_history=home_history,
        away_history=away_history,
        windows=windows,
        h2h_history=h2h_records,
        league_avg_goals=league_avg_goals.get(int(league_id), 1.35),
        referee_profiles=referee_profiles,
        referee_name=ref_name,
        elo_snapshot=elo_snap,
    )

    # Ensure all contractual features exist and are float (match training default of 0.0).
    for feature_name in FEATURE_NAMES:
        payload[feature_name] = float(payload.get(feature_name, 0.0))

    return payload
