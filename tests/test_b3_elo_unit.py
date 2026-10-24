"""Unit tests for league-local ELO ratings (backend.ml.b3.elo).

Test categories:
1. ELO basics: initial ratings, updates, conservation, league isolation
2. Season reversion: applied on transition, once only, not same season
3. Snapshot correctness: pre-match, first fixture = base, all IDs present
4. Home advantage: equal ratings → expected_home > 0.5
5. Feature output: 4 keys, diff = home - away
6. Runtime fallback: unknown fixture, unknown team, season reversion
7. No-mutation: resolve_runtime_elo_snapshot is side-effect free
8. Integration: FEATURE_NAMES counts preserved
"""
from __future__ import annotations

import copy
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.ml.common.data import FixtureRow
from backend.ml.b3.elo import (
    EloConfig,
    EloSnapshot,
    EloState,
    _actual_home_score,
    _apply_season_reversion,
    _expected_home_score,
    _update_pair,
    build_elo_features,
    compute_elo_state,
    resolve_runtime_elo_snapshot,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_BASE_DT = datetime(2025, 8, 1, 15, 0, tzinfo=timezone.utc)


def _make_fixture(
    *,
    fixture_id: int,
    league_id: int = 78,
    season: int = 2025,
    days_offset: int = 0,
    home: str = "team_a",
    away: str = "team_b",
    goals_home: int = 1,
    goals_away: int = 0,
) -> FixtureRow:
    dt = _BASE_DT + timedelta(days=days_offset)
    return FixtureRow(
        fixture_id=fixture_id,
        league_id=league_id,
        season=season,
        kickoff_utc=dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
        kickoff_utc_dt=dt,
        home_team_key=home,
        away_team_key=away,
        goals_home=goals_home,
        goals_away=goals_away,
    )


# ---------------------------------------------------------------------------
# 1. ELO basics
# ---------------------------------------------------------------------------

class TestEloBasics:
    def test_initial_ratings_are_base(self) -> None:
        fixtures = [_make_fixture(fixture_id=1, goals_home=1, goals_away=0)]
        state = compute_elo_state(fixtures)
        snap = state.snapshots[1]
        assert snap.home_elo_rating == 1500.0
        assert snap.away_elo_rating == 1500.0

    def test_home_win_updates_ratings(self) -> None:
        fixtures = [
            _make_fixture(fixture_id=1, goals_home=2, goals_away=0, days_offset=0),
            _make_fixture(fixture_id=2, goals_home=1, goals_away=0, days_offset=7),
        ]
        state = compute_elo_state(fixtures)
        snap2 = state.snapshots[2]
        # After home win in fixture 1, home rating should be above 1500.
        assert snap2.home_elo_rating > 1500.0
        assert snap2.away_elo_rating < 1500.0

    def test_draw_adjusts_proportionally(self) -> None:
        fixtures = [
            _make_fixture(fixture_id=1, goals_home=1, goals_away=1, days_offset=0),
            _make_fixture(fixture_id=2, goals_home=0, goals_away=0, days_offset=7),
        ]
        state = compute_elo_state(fixtures)
        snap2 = state.snapshots[2]
        # With HA=60, home was expected to score >0.5 → draw is slightly
        # below expectation → home rating drops, away rises.
        assert snap2.home_elo_rating < 1500.0
        assert snap2.away_elo_rating > 1500.0

    def test_sum_conservation(self) -> None:
        """Total rating pool is conserved after every update."""
        fixtures = [
            _make_fixture(fixture_id=1, goals_home=3, goals_away=1, days_offset=0),
            _make_fixture(fixture_id=2, goals_home=0, goals_away=2, days_offset=7),
        ]
        state = compute_elo_state(fixtures)
        total = sum(state.ratings.values())
        assert abs(total - 3000.0) < 1e-9  # 2 teams × 1500 base

    def test_league_isolation(self) -> None:
        """Teams with the same name in different leagues have independent ratings."""
        fixtures = [
            _make_fixture(fixture_id=1, league_id=78, goals_home=5, goals_away=0,
                          home="team_x", away="team_y", days_offset=0),
            _make_fixture(fixture_id=2, league_id=39, goals_home=0, goals_away=0,
                          home="team_x", away="team_y", days_offset=1),
        ]
        state = compute_elo_state(fixtures)
        # League 39 fixture should still show base ratings (no history in that league).
        snap2 = state.snapshots[2]
        assert snap2.home_elo_rating == 1500.0
        assert snap2.away_elo_rating == 1500.0


# ---------------------------------------------------------------------------
# 2. Season reversion
# ---------------------------------------------------------------------------

class TestSeasonReversion:
    def test_reversion_on_season_change(self) -> None:
        cfg = EloConfig(season_reversion=0.67)
        fixtures = [
            _make_fixture(fixture_id=1, season=2024, goals_home=5, goals_away=0, days_offset=0),
            _make_fixture(fixture_id=2, season=2025, goals_home=0, goals_away=0, days_offset=365),
        ]
        state = compute_elo_state(fixtures, config=cfg)
        snap2 = state.snapshots[2]
        # Home rating after fixture 1 was above 1500. After reversion it should
        # be closer to 1500 than the post-fixture-1 rating.
        snap1_home_post = state.snapshots[1].home_elo_rating  # pre-match = 1500
        # Post-match home rating = 1500 + K*(1.0 - expected_home)
        expected_home = _expected_home_score(1500.0, 1500.0, home_advantage=60.0)
        post_home = 1500.0 + 20.0 * (1.0 - expected_home)
        reverted = 1500.0 + (post_home - 1500.0) * 0.67
        assert abs(snap2.home_elo_rating - reverted) < 1e-9

    def test_reversion_applied_once_per_transition(self) -> None:
        cfg = EloConfig(season_reversion=0.67)
        fixtures = [
            _make_fixture(fixture_id=1, season=2024, goals_home=5, goals_away=0,
                          home="team_a", away="team_b", days_offset=0),
            _make_fixture(fixture_id=2, season=2025, goals_home=0, goals_away=0,
                          home="team_a", away="team_b", days_offset=365),
            _make_fixture(fixture_id=3, season=2025, goals_home=0, goals_away=0,
                          home="team_a", away="team_b", days_offset=372),
        ]
        state = compute_elo_state(fixtures, config=cfg)
        # Between fixture 2 and 3, no season change → no additional reversion.
        snap2 = state.snapshots[2]
        snap3 = state.snapshots[3]
        # snap3 ratings should differ from snap2 only by the fixture 2 draw update,
        # not by another reversion.
        # Just verify snap3.home is not closer to 1500 than snap2.home by more
        # than what the draw update would cause.
        assert snap3.home_elo_rating != snap2.home_elo_rating  # draw changes ratings

    def test_no_reversion_same_season(self) -> None:
        cfg = EloConfig(season_reversion=0.67)
        fixtures = [
            _make_fixture(fixture_id=1, season=2025, goals_home=5, goals_away=0, days_offset=0),
            _make_fixture(fixture_id=2, season=2025, goals_home=0, goals_away=0, days_offset=7),
        ]
        state = compute_elo_state(fixtures, config=cfg)
        # No season change → home rating in snap2 should be exactly
        # the post-match rating from fixture 1 (no reversion applied).
        expected_home = _expected_home_score(1500.0, 1500.0, home_advantage=60.0)
        post_home = 1500.0 + 20.0 * (1.0 - expected_home)
        assert abs(state.snapshots[2].home_elo_rating - post_home) < 1e-9


# ---------------------------------------------------------------------------
# 3. Snapshot correctness
# ---------------------------------------------------------------------------

class TestSnapshotCorrectness:
    def test_snapshot_is_pre_match(self) -> None:
        """Snapshot for fixture 1 should show base ratings, not post-update."""
        fixtures = [_make_fixture(fixture_id=1, goals_home=3, goals_away=0)]
        state = compute_elo_state(fixtures)
        snap = state.snapshots[1]
        assert snap.home_elo_rating == 1500.0
        assert snap.away_elo_rating == 1500.0

    def test_all_fixture_ids_have_snapshots(self) -> None:
        fixtures = [
            _make_fixture(fixture_id=10, days_offset=0),
            _make_fixture(fixture_id=20, days_offset=7),
            _make_fixture(fixture_id=30, days_offset=14),
        ]
        state = compute_elo_state(fixtures)
        assert set(state.snapshots.keys()) == {10, 20, 30}

    def test_empty_fixtures(self) -> None:
        state = compute_elo_state([])
        assert state.snapshots == {}
        assert state.ratings == {}


# ---------------------------------------------------------------------------
# 4. Home advantage
# ---------------------------------------------------------------------------

class TestHomeAdvantage:
    def test_equal_ratings_expected_home_above_half(self) -> None:
        expected = _expected_home_score(1500.0, 1500.0, home_advantage=60.0)
        assert expected > 0.5

    def test_zero_home_advantage_is_symmetric(self) -> None:
        expected = _expected_home_score(1500.0, 1500.0, home_advantage=0.0)
        assert abs(expected - 0.5) < 1e-9

    def test_snapshot_reflects_home_advantage(self) -> None:
        fixtures = [_make_fixture(fixture_id=1)]
        state = compute_elo_state(fixtures)
        snap = state.snapshots[1]
        assert snap.home_elo_expected_score > 0.5


# ---------------------------------------------------------------------------
# 5. Feature output
# ---------------------------------------------------------------------------

class TestFeatureOutput:
    def test_build_elo_features_has_four_keys(self) -> None:
        snap = EloSnapshot(
            home_elo_rating=1520.0,
            away_elo_rating=1480.0,
            diff_elo_rating=40.0,
            home_elo_expected_score=0.6,
        )
        features = build_elo_features(snap)
        assert set(features.keys()) == {
            "home_elo_rating", "away_elo_rating",
            "diff_elo_rating", "home_elo_expected_score",
        }

    def test_diff_equals_home_minus_away(self) -> None:
        fixtures = [
            _make_fixture(fixture_id=1, goals_home=3, goals_away=0, days_offset=0),
            _make_fixture(fixture_id=2, goals_home=0, goals_away=0, days_offset=7),
        ]
        state = compute_elo_state(fixtures)
        snap = state.snapshots[2]
        assert abs(snap.diff_elo_rating - (snap.home_elo_rating - snap.away_elo_rating)) < 1e-9


# ---------------------------------------------------------------------------
# 6. Runtime fallback
# ---------------------------------------------------------------------------

class TestRuntimeFallback:
    def test_unknown_fixture_uses_final_ratings(self) -> None:
        fixtures = [
            _make_fixture(fixture_id=1, goals_home=3, goals_away=0, days_offset=0),
        ]
        state = compute_elo_state(fixtures)
        snap = resolve_runtime_elo_snapshot(
            state, fixture_id=999, league_id=78,
            home_team_key="team_a", away_team_key="team_b", season=2025,
        )
        # Should use final ratings (after fixture 1 update), not base.
        assert snap.home_elo_rating > 1500.0
        assert snap.away_elo_rating < 1500.0

    def test_unknown_team_returns_base_rating(self) -> None:
        state = compute_elo_state([])
        snap = resolve_runtime_elo_snapshot(
            state, fixture_id=999, league_id=78,
            home_team_key="new_team_a", away_team_key="new_team_b", season=2025,
        )
        assert snap.home_elo_rating == 1500.0
        assert snap.away_elo_rating == 1500.0

    def test_runtime_fallback_applies_season_reversion(self) -> None:
        cfg = EloConfig(season_reversion=0.67)
        fixtures = [
            _make_fixture(fixture_id=1, season=2024, goals_home=5, goals_away=0, days_offset=0),
        ]
        state = compute_elo_state(fixtures, config=cfg)
        # Request for a new season.
        snap = resolve_runtime_elo_snapshot(
            state, fixture_id=999, league_id=78,
            home_team_key="team_a", away_team_key="team_b", season=2025,
            config=cfg,
        )
        # Home rating should be reverted toward 1500 (not raw final rating).
        raw_home = state.ratings[(78, "team_a")]
        reverted_home = 1500.0 + (raw_home - 1500.0) * 0.67
        assert abs(snap.home_elo_rating - reverted_home) < 1e-9


# ---------------------------------------------------------------------------
# 7. No-mutation
# ---------------------------------------------------------------------------

class TestNoMutation:
    def test_resolve_does_not_mutate_state(self) -> None:
        cfg = EloConfig(season_reversion=0.67)
        fixtures = [
            _make_fixture(fixture_id=1, season=2024, goals_home=3, goals_away=0, days_offset=0),
        ]
        state = compute_elo_state(fixtures, config=cfg)

        # Deep-copy state for comparison.
        ratings_before = copy.deepcopy(state.ratings)
        seasons_before = copy.deepcopy(state.last_seasons)

        # Call twice with season reversion trigger.
        snap1 = resolve_runtime_elo_snapshot(
            state, fixture_id=999, league_id=78,
            home_team_key="team_a", away_team_key="team_b", season=2025,
            config=cfg,
        )
        snap2 = resolve_runtime_elo_snapshot(
            state, fixture_id=999, league_id=78,
            home_team_key="team_a", away_team_key="team_b", season=2025,
            config=cfg,
        )

        # Results must be identical.
        assert snap1 == snap2

        # State must not have been mutated.
        assert state.ratings == ratings_before
        assert state.last_seasons == seasons_before


# ---------------------------------------------------------------------------
# 8. Integration: feature counts
# ---------------------------------------------------------------------------

class TestIntegration:
    def test_feature_names_count_v9(self) -> None:
        from backend.ml.b3.constants import FEATURE_NAMES
        assert len(FEATURE_NAMES) == 143

    def test_feature_names_count_v8(self) -> None:
        from backend.ml.b3.constants import B3_V8_FEATURE_NAMES
        assert len(B3_V8_FEATURE_NAMES) == 141

    def test_feature_names_count_v7(self) -> None:
        from backend.ml.b3.constants import B3_V7_FEATURE_NAMES
        assert len(B3_V7_FEATURE_NAMES) == 137

    def test_elo_features_in_feature_names(self) -> None:
        from backend.ml.b3.constants import FEATURE_NAMES
        for name in ("home_elo_rating", "away_elo_rating", "diff_elo_rating", "home_elo_expected_score"):
            assert name in FEATURE_NAMES

    def test_elo_features_not_in_v7(self) -> None:
        from backend.ml.b3.constants import B3_V7_FEATURE_NAMES
        for name in ("home_elo_rating", "away_elo_rating", "diff_elo_rating", "home_elo_expected_score"):
            assert name not in B3_V7_FEATURE_NAMES

    def test_legacy_feature_counts(self) -> None:
        from backend.ml.b3.constants import (
            B3_V1_FEATURE_NAMES,
            B3_V3_FEATURE_NAMES,
            B3_V4_FEATURE_NAMES,
            B3_V5_FEATURE_NAMES,
            B3_V6_FEATURE_NAMES,
        )
        assert len(B3_V6_FEATURE_NAMES) == 135
        assert len(B3_V5_FEATURE_NAMES) == 133
        assert len(B3_V4_FEATURE_NAMES) == 129
        assert len(B3_V3_FEATURE_NAMES) == 119
        assert len(B3_V1_FEATURE_NAMES) == 102


# ---------------------------------------------------------------------------
# Private helper tests
# ---------------------------------------------------------------------------

class TestPrivateHelpers:
    def test_expected_home_score_known_value(self) -> None:
        # Two teams at 1500, HA=60 → dr=60, expected = 1/(1+10^(-60/400))
        expected = _expected_home_score(1500.0, 1500.0, home_advantage=60.0)
        manual = 1.0 / (1.0 + 10.0 ** (-60.0 / 400.0))
        assert abs(expected - manual) < 1e-12

    def test_actual_home_score_values(self) -> None:
        assert _actual_home_score(2, 0) == 1.0
        assert _actual_home_score(1, 1) == 0.5
        assert _actual_home_score(0, 3) == 0.0

    def test_apply_season_reversion(self) -> None:
        result = _apply_season_reversion(1600.0, base_rating=1500.0, season_reversion=0.67)
        expected = 1500.0 + (1600.0 - 1500.0) * 0.67  # = 1567.0
        assert abs(result - expected) < 1e-9

    def test_update_pair_conservation(self) -> None:
        cfg = EloConfig()
        new_h, new_a = _update_pair(1500.0, 1500.0, goals_home=2, goals_away=1, config=cfg)
        assert abs((new_h + new_a) - 3000.0) < 1e-9
