"""Unit tests for B3 head-to-head (H2H) features."""

from __future__ import annotations

import math
from datetime import datetime, timezone

import pytest

from backend.ml.b3.constants import B3_V1_FEATURE_NAMES, FEATURE_NAMES, SCHEMA_VERSION
from backend.ml.b3.features import H2HFixtureRecord, build_h2h_features


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _dt(year: int, month: int, day: int) -> datetime:
    return datetime(year, month, day, tzinfo=timezone.utc)


def _record(home: str, away: str, gh: int, ga: int, dt: datetime) -> H2HFixtureRecord:
    return H2HFixtureRecord(
        home_team_key=home,
        away_team_key=away,
        goals_home=gh,
        goals_away=ga,
        kickoff_utc_dt=dt,
    )


# ---------------------------------------------------------------------------
# TestBuildH2HFeatures
# ---------------------------------------------------------------------------

class TestBuildH2HFeatures:
    """Tests for build_h2h_features()."""

    def test_no_history_returns_zeros(self):
        result = build_h2h_features(
            [],
            home_team_key="team_a",
            away_team_key="team_b",
            current_kickoff_utc_dt=_dt(2025, 6, 1),
        )
        assert result["h2h_matches_played"] == 0.0
        assert result["h2h_home_wins"] == 0.0
        assert result["h2h_home_win_rate"] == 0.0
        assert result["h2h_avg_total_goals"] == 0.0

    def test_irrelevant_fixtures_ignored(self):
        """Fixtures not involving both teams are filtered out."""
        history = [
            _record("team_a", "team_c", 2, 0, _dt(2025, 1, 1)),
            _record("team_b", "team_d", 1, 1, _dt(2025, 2, 1)),
        ]
        result = build_h2h_features(
            history,
            home_team_key="team_a",
            away_team_key="team_b",
            current_kickoff_utc_dt=_dt(2025, 6, 1),
        )
        assert result["h2h_matches_played"] == 0.0

    def test_single_meeting_home_win(self):
        history = [_record("team_a", "team_b", 3, 1, _dt(2025, 1, 1))]
        result = build_h2h_features(
            history,
            home_team_key="team_a",
            away_team_key="team_b",
            current_kickoff_utc_dt=_dt(2025, 6, 1),
        )
        assert result["h2h_matches_played"] == 1.0
        assert result["h2h_home_wins"] == 1.0
        assert result["h2h_draws"] == 0.0
        assert result["h2h_away_wins"] == 0.0
        # Rate features scaled by sqrt(n)/sqrt(last_n) confidence (n=1, last_n=5).
        c1 = math.sqrt(1) / math.sqrt(5)
        assert result["h2h_home_win_rate"] == pytest.approx(1.0 * c1)
        assert result["h2h_avg_total_goals"] == pytest.approx(4.0 * c1)
        assert result["h2h_home_avg_goals"] == pytest.approx(3.0 * c1)
        assert result["h2h_away_avg_goals"] == pytest.approx(1.0 * c1)

    def test_venue_swap_perspective(self):
        """When the historical match had reversed venue, goals are flipped."""
        # In history: team_b was home, team_a was away. team_b won 2-0.
        history = [_record("team_b", "team_a", 2, 0, _dt(2025, 1, 1))]
        # Now team_a is home — so from team_a's perspective: 0 goals, team_b had 2.
        result = build_h2h_features(
            history,
            home_team_key="team_a",
            away_team_key="team_b",
            current_kickoff_utc_dt=_dt(2025, 6, 1),
        )
        assert result["h2h_matches_played"] == 1.0
        assert result["h2h_home_wins"] == 0.0  # team_a lost
        assert result["h2h_away_wins"] == 1.0  # team_b won
        c1 = math.sqrt(1) / math.sqrt(5)
        assert result["h2h_home_avg_goals"] == pytest.approx(0.0 * c1)
        assert result["h2h_away_avg_goals"] == pytest.approx(2.0 * c1)

    def test_draw(self):
        history = [_record("team_a", "team_b", 1, 1, _dt(2025, 1, 1))]
        result = build_h2h_features(
            history,
            home_team_key="team_a",
            away_team_key="team_b",
            current_kickoff_utc_dt=_dt(2025, 6, 1),
        )
        assert result["h2h_draws"] == 1.0
        assert result["h2h_home_wins"] == 0.0
        assert result["h2h_away_wins"] == 0.0

    def test_chronological_guard(self):
        """Fixtures at or after current kickoff are excluded."""
        history = [
            _record("team_a", "team_b", 2, 0, _dt(2025, 6, 1)),  # same time
            _record("team_a", "team_b", 1, 0, _dt(2025, 7, 1)),  # future
        ]
        result = build_h2h_features(
            history,
            home_team_key="team_a",
            away_team_key="team_b",
            current_kickoff_utc_dt=_dt(2025, 6, 1),
        )
        assert result["h2h_matches_played"] == 0.0

    def test_last_n_limit(self):
        """Only the most recent last_n meetings are used."""
        history = [
            _record("team_a", "team_b", 5, 0, _dt(2025, 1, 1)),  # old, should be excluded
            _record("team_a", "team_b", 1, 0, _dt(2025, 2, 1)),
            _record("team_b", "team_a", 0, 1, _dt(2025, 3, 1)),  # team_a won (was away)
        ]
        result = build_h2h_features(
            history,
            home_team_key="team_a",
            away_team_key="team_b",
            current_kickoff_utc_dt=_dt(2025, 6, 1),
            last_n=2,
        )
        assert result["h2h_matches_played"] == 2.0
        # Both recent matches: team_a won both
        assert result["h2h_home_wins"] == 2.0
        assert result["h2h_avg_total_goals"] == 1.0  # (1+0 + 1+0) / 2

    def test_multiple_meetings_aggregation(self):
        history = [
            _record("team_a", "team_b", 2, 1, _dt(2025, 1, 1)),  # home win
            _record("team_b", "team_a", 3, 0, _dt(2025, 2, 1)),  # team_b home, team_a away => team_a: 0, team_b: 3 => away win
            _record("team_a", "team_b", 1, 1, _dt(2025, 3, 1)),  # draw
        ]
        result = build_h2h_features(
            history,
            home_team_key="team_a",
            away_team_key="team_b",
            current_kickoff_utc_dt=_dt(2025, 6, 1),
        )
        assert result["h2h_matches_played"] == 3.0
        assert result["h2h_home_wins"] == 1.0
        assert result["h2h_draws"] == 1.0
        assert result["h2h_away_wins"] == 1.0
        # Rate features scaled by sqrt(n)/sqrt(last_n) (n=3, last_n=5).
        c3 = math.sqrt(3) / math.sqrt(5)
        assert result["h2h_home_win_rate"] == pytest.approx(1 / 3 * c3)
        # Total goals: (2+1) + (0+3) + (1+1) = 8, avg = 8/3
        assert result["h2h_avg_total_goals"] == pytest.approx(8 / 3 * c3)
        # Home (team_a) goals: 2 + 0 + 1 = 3, avg = 1.0
        assert result["h2h_home_avg_goals"] == pytest.approx(1.0 * c3)
        # Away (team_b) goals: 1 + 3 + 1 = 5, avg = 5/3
        assert result["h2h_away_avg_goals"] == pytest.approx(5 / 3 * c3)

    def test_returns_all_eight_keys(self):
        result = build_h2h_features(
            [],
            home_team_key="team_a",
            away_team_key="team_b",
            current_kickoff_utc_dt=_dt(2025, 6, 1),
        )
        expected_keys = {
            "h2h_matches_played",
            "h2h_home_wins",
            "h2h_draws",
            "h2h_away_wins",
            "h2h_home_win_rate",
            "h2h_avg_total_goals",
            "h2h_home_avg_goals",
            "h2h_away_avg_goals",
        }
        assert set(result.keys()) == expected_keys


# ---------------------------------------------------------------------------
# TestConstants
# ---------------------------------------------------------------------------

class TestH2HConstants:
    """Tests for H2H-related constants."""

    def test_feature_count_v2(self):
        # 143 = 102 base + 6 corner/card + 4 corner/card diffs + 8 H2H + 11 league one-hot + 4 league-normalized goals + 2 referee + 2 congestion + 4 ELO
        assert len(FEATURE_NAMES) == 143

    def test_feature_count_v1(self):
        # V1 excludes H2H, league one-hot, and league-normalized features (119 - 17 = 102)
        assert len(B3_V1_FEATURE_NAMES) == 102

    def test_v1_has_no_h2h(self):
        for name in B3_V1_FEATURE_NAMES:
            assert not name.startswith("h2h_"), f"v1 should not contain {name}"

    def test_v2_has_h2h(self):
        h2h_names = [n for n in FEATURE_NAMES if n.startswith("h2h_")]
        assert len(h2h_names) == 8

    def test_schema_version_is_v9(self):
        assert SCHEMA_VERSION == "b3_v9"
