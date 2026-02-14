from __future__ import annotations

from typing import Dict, List, Tuple

SCHEMA_VERSION = "b2_v1"
DEFAULT_LAST_N = 10
NO_HISTORY_DAYS_SINCE_LAST_MATCH = 999.0

TARGET_MARKET_IDS: Tuple[int, ...] = (1, 5, 8)

FEATURE_NAMES: List[str] = [
    "league_id",
    "season",
    "home_points_per_game_last_n",
    "home_win_rate_last_n",
    "home_draw_rate_last_n",
    "home_loss_rate_last_n",
    "home_avg_goals_for_last_n",
    "home_avg_goals_against_last_n",
    "home_goal_diff_last_n",
    "home_over25_rate_last_n",
    "home_btts_rate_last_n",
    "home_clean_sheet_rate_last_n",
    "home_fail_to_score_rate_last_n",
    "home_days_since_last_match",
    "away_points_per_game_last_n",
    "away_win_rate_last_n",
    "away_draw_rate_last_n",
    "away_loss_rate_last_n",
    "away_avg_goals_for_last_n",
    "away_avg_goals_against_last_n",
    "away_goal_diff_last_n",
    "away_over25_rate_last_n",
    "away_btts_rate_last_n",
    "away_clean_sheet_rate_last_n",
    "away_fail_to_score_rate_last_n",
    "away_days_since_last_match",
    "diff_points_per_game_last_n",
    "diff_goal_diff_last_n",
    "diff_over25_rate_last_n",
    "diff_btts_rate_last_n",
]

MARKET_CLASS_CONTRACTS: Dict[int, Dict[str, object]] = {
    1: {
        "class_order": ["home", "draw", "away"],
        "label_to_int": {"home": 0, "draw": 1, "away": 2},
        "int_to_label": {"0": "home", "1": "draw", "2": "away"},
    },
    5: {
        "class_order": ["over", "under"],
        "label_to_int": {"over": 0, "under": 1},
        "int_to_label": {"0": "over", "1": "under"},
    },
    8: {
        "class_order": ["yes", "no"],
        "label_to_int": {"yes": 0, "no": 1},
        "int_to_label": {"0": "yes", "1": "no"},
    },
}

