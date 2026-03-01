"""Tests for backend.ml.b3.features — window features, venue form, streaks, exp-decay, stats."""
from datetime import datetime, timedelta, timezone
import sys
from pathlib import Path

import pytest

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.append(str(BASE_DIR))

from backend.ml.b3.constants import NO_HISTORY_DAYS_SINCE_LAST_MATCH
from backend.ml.b3.features import (
    TeamViewMatch,
    build_exp_decay_goal_diff,
    build_streak_features,
    build_team_stats_window_features,
    build_team_window_features,
    build_venue_form_features,
    compute_days_since_last_match,
)


def _make_match(
    *,
    days_ago: int = 0,
    goals_for: int = 1,
    goals_against: int = 0,
    is_home: bool = True,
    shots_on_goal: int | None = None,
    possession: float | None = None,
    corner_kicks: int | None = None,
    yellow_cards: int | None = None,
    total_shots: int | None = None,
    expected_goals: float | None = None,
    pass_accuracy: float | None = None,
) -> TeamViewMatch:
    kickoff = datetime(2026, 2, 1, 12, 0, tzinfo=timezone.utc) - timedelta(days=days_ago)
    return TeamViewMatch(
        kickoff_utc_dt=kickoff,
        goals_for=goals_for,
        goals_against=goals_against,
        is_home=is_home,
        shots_on_goal=shots_on_goal,
        possession=possession,
        corner_kicks=corner_kicks,
        yellow_cards=yellow_cards,
        total_shots=total_shots,
        expected_goals=expected_goals,
        pass_accuracy=pass_accuracy,
    )


NOW = datetime(2026, 2, 1, 12, 0, tzinfo=timezone.utc)


# ---------------------------------------------------------------------------
# build_team_window_features
# ---------------------------------------------------------------------------

class TestBuildTeamWindowFeatures:
    def test_empty_history_returns_zeros(self) -> None:
        result = build_team_window_features([], current_kickoff_utc_dt=NOW, last_n=5)
        assert f"points_per_game_last_5" in result
        for key, value in result.items():
            assert value == 0.0, f"Expected 0.0 for {key}"

    def test_suffix_matches_window(self) -> None:
        history = [_make_match(days_ago=1)]
        result_5 = build_team_window_features(history, current_kickoff_utc_dt=NOW, last_n=5)
        result_10 = build_team_window_features(history, current_kickoff_utc_dt=NOW, last_n=10)
        assert all("_last_5" in k for k in result_5)
        assert all("_last_10" in k for k in result_10)

    def test_all_wins(self) -> None:
        history = [_make_match(days_ago=i, goals_for=2, goals_against=0) for i in range(5, 0, -1)]
        result = build_team_window_features(history, current_kickoff_utc_dt=NOW, last_n=5)
        assert result["win_rate_last_5"] == 1.0
        assert result["draw_rate_last_5"] == 0.0
        assert result["loss_rate_last_5"] == 0.0
        assert result["points_per_game_last_5"] == 3.0
        assert result["clean_sheet_rate_last_5"] == 1.0

    def test_mixed_results(self) -> None:
        history = [
            _make_match(days_ago=3, goals_for=2, goals_against=0),  # win
            _make_match(days_ago=2, goals_for=1, goals_against=1),  # draw
            _make_match(days_ago=1, goals_for=0, goals_against=2),  # loss
        ]
        result = build_team_window_features(history, current_kickoff_utc_dt=NOW, last_n=5)
        assert abs(result["win_rate_last_5"] - 1.0 / 3.0) < 1e-9
        assert abs(result["draw_rate_last_5"] - 1.0 / 3.0) < 1e-9
        assert abs(result["loss_rate_last_5"] - 1.0 / 3.0) < 1e-9

    def test_window_truncates_to_last_n(self) -> None:
        history = [_make_match(days_ago=i, goals_for=1, goals_against=0) for i in range(10, 0, -1)]
        result = build_team_window_features(history, current_kickoff_utc_dt=NOW, last_n=3)
        # Only last 3 matches used
        assert result["win_rate_last_3"] == 1.0

    def test_over25_and_btts_rates(self) -> None:
        history = [
            _make_match(days_ago=2, goals_for=2, goals_against=1),  # o2.5=yes, btts=yes
            _make_match(days_ago=1, goals_for=1, goals_against=0),  # o2.5=no, btts=no
        ]
        result = build_team_window_features(history, current_kickoff_utc_dt=NOW, last_n=5)
        assert result["over25_rate_last_5"] == 0.5
        assert result["btts_rate_last_5"] == 0.5

    def test_invalid_last_n_raises(self) -> None:
        with pytest.raises(ValueError, match="last_n must be > 0"):
            build_team_window_features([], current_kickoff_utc_dt=NOW, last_n=0)


# ---------------------------------------------------------------------------
# compute_days_since_last_match
# ---------------------------------------------------------------------------

class TestComputeDaysSinceLastMatch:
    def test_empty_history(self) -> None:
        result = compute_days_since_last_match([], current_kickoff_utc_dt=NOW)
        assert result == NO_HISTORY_DAYS_SINCE_LAST_MATCH

    def test_one_match_7_days_ago(self) -> None:
        history = [_make_match(days_ago=7)]
        result = compute_days_since_last_match(history, current_kickoff_utc_dt=NOW)
        assert abs(result - 7.0) < 1e-9

    def test_uses_last_match_only(self) -> None:
        history = [
            _make_match(days_ago=14),
            _make_match(days_ago=3),
        ]
        result = compute_days_since_last_match(history, current_kickoff_utc_dt=NOW)
        assert abs(result - 3.0) < 1e-9


# ---------------------------------------------------------------------------
# build_venue_form_features
# ---------------------------------------------------------------------------

class TestBuildVenueFormFeatures:
    def test_empty_history(self) -> None:
        result = build_venue_form_features([], current_kickoff_utc_dt=NOW, last_n=5, venue_home=True)
        assert "venue_points_per_game_last_5" in result
        assert result["venue_days_since_last_match"] == NO_HISTORY_DAYS_SINCE_LAST_MATCH

    def test_filters_by_venue(self) -> None:
        history = [
            _make_match(days_ago=3, is_home=True, goals_for=3, goals_against=0),
            _make_match(days_ago=2, is_home=False, goals_for=0, goals_against=3),
            _make_match(days_ago=1, is_home=True, goals_for=2, goals_against=0),
        ]
        home_result = build_venue_form_features(history, current_kickoff_utc_dt=NOW, last_n=5, venue_home=True)
        assert home_result["venue_win_rate_last_5"] == 1.0  # both home matches are wins

        away_result = build_venue_form_features(history, current_kickoff_utc_dt=NOW, last_n=5, venue_home=False)
        assert away_result["venue_loss_rate_last_5"] == 1.0  # only away match is a loss


# ---------------------------------------------------------------------------
# build_streak_features
# ---------------------------------------------------------------------------

class TestBuildStreakFeatures:
    def test_empty_history(self) -> None:
        result = build_streak_features([])
        assert result == {"current_streak_wins": 0.0, "current_streak_draws": 0.0, "current_streak_losses": 0.0}

    def test_three_consecutive_wins(self) -> None:
        history = [_make_match(days_ago=i, goals_for=2, goals_against=0) for i in range(3, 0, -1)]
        result = build_streak_features(history)
        assert result["current_streak_wins"] == 3.0
        assert result["current_streak_draws"] == 0.0
        assert result["current_streak_losses"] == 0.0

    def test_streak_broken_by_different_result(self) -> None:
        history = [
            _make_match(days_ago=4, goals_for=2, goals_against=0),  # win
            _make_match(days_ago=3, goals_for=0, goals_against=1),  # loss (breaks streak)
            _make_match(days_ago=2, goals_for=3, goals_against=0),  # win
            _make_match(days_ago=1, goals_for=1, goals_against=0),  # win
        ]
        result = build_streak_features(history)
        assert result["current_streak_wins"] == 2.0  # last 2 wins
        assert result["current_streak_losses"] == 0.0

    def test_draw_streak(self) -> None:
        history = [
            _make_match(days_ago=2, goals_for=1, goals_against=1),
            _make_match(days_ago=1, goals_for=0, goals_against=0),
        ]
        result = build_streak_features(history)
        assert result["current_streak_draws"] == 2.0


# ---------------------------------------------------------------------------
# build_exp_decay_goal_diff
# ---------------------------------------------------------------------------

class TestBuildExpDecayGoalDiff:
    def test_empty_history(self) -> None:
        assert build_exp_decay_goal_diff([]) == 0.0

    def test_single_match(self) -> None:
        history = [_make_match(goals_for=3, goals_against=1)]
        result = build_exp_decay_goal_diff(history)
        assert abs(result - 2.0) < 1e-9

    def test_recent_matches_weighted_more(self) -> None:
        # Old loss, recent win — should be positive
        history = [
            _make_match(days_ago=10, goals_for=0, goals_against=3),  # -3
            _make_match(days_ago=1, goals_for=3, goals_against=0),   # +3
        ]
        result = build_exp_decay_goal_diff(history)
        assert result > 0.0  # recent win outweighs old loss


# ---------------------------------------------------------------------------
# build_team_stats_window_features
# ---------------------------------------------------------------------------

class TestBuildTeamStatsWindowFeatures:
    def test_no_stats_returns_zeros(self) -> None:
        history = [_make_match(days_ago=1)]  # no stats set
        result = build_team_stats_window_features(history, last_n=5)
        assert result["avg_shots_on_goal_last_5"] == 0.0
        assert result["avg_possession_last_5"] == 0.0

    def test_with_stats(self) -> None:
        history = [
            _make_match(days_ago=2, shots_on_goal=5, possession=60.0, corner_kicks=4),
            _make_match(days_ago=1, shots_on_goal=3, possession=40.0, corner_kicks=6),
        ]
        result = build_team_stats_window_features(history, last_n=5)
        assert result["avg_shots_on_goal_last_5"] == 4.0  # (5+3)/2
        assert result["avg_possession_last_5"] == 50.0    # (60+40)/2
        assert result["avg_corners_last_5"] == 5.0         # (4+6)/2

    def test_partial_stats_skips_none(self) -> None:
        history = [
            _make_match(days_ago=2, shots_on_goal=5, possession=None),
            _make_match(days_ago=1, shots_on_goal=3, possession=50.0),
        ]
        result = build_team_stats_window_features(history, last_n=5)
        assert result["avg_shots_on_goal_last_5"] == 4.0   # (5+3)/2
        assert result["avg_possession_last_5"] == 50.0      # only 1 valid value

    def test_all_seven_stat_keys_present(self) -> None:
        result = build_team_stats_window_features([], last_n=5)
        expected_keys = {
            "avg_shots_on_goal_last_5",
            "avg_possession_last_5",
            "avg_corners_last_5",
            "avg_yellow_cards_last_5",
            "avg_total_shots_last_5",
            "avg_xg_last_5",
            "avg_pass_accuracy_last_5",
        }
        assert set(result.keys()) == expected_keys
