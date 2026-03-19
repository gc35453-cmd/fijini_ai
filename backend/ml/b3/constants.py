from __future__ import annotations

from typing import Dict, List, Tuple

SCHEMA_VERSION = "b3_v3"
B3_V1_SCHEMA_VERSION = "b3_v1"
DEFAULT_WINDOWS: Tuple[int, ...] = (5, 10)
NO_HISTORY_DAYS_SINCE_LAST_MATCH = 999.0

TARGET_MARKET_IDS: Tuple[int, ...] = (1, 5, 8, 10, 45, 80, 31)

# Supported league IDs for one-hot encoding (order matters for feature positions).
SUPPORTED_LEAGUE_IDS: Tuple[int, ...] = (78, 39, 140, 135, 88)

# Leagues used for training.
TRAINING_LEAGUE_IDS: Tuple[int, ...] = (78, 39, 140, 135, 88)

# ---------------------------------------------------------------------------
# Stat names produced by build_team_window_features (suffix = _last_{N}).
# These are the 11 core rate/avg features + 1 recency feature per team.
# ---------------------------------------------------------------------------
_FORM_STAT_NAMES: Tuple[str, ...] = (
    "points_per_game",
    "win_rate",
    "draw_rate",
    "loss_rate",
    "avg_goals_for",
    "avg_goals_against",
    "goal_diff",
    "over25_rate",
    "btts_rate",
    "clean_sheet_rate",
    "fail_to_score_rate",
)

# Stats from match statistics (fixture_statistics table).
_MATCH_STAT_NAMES: Tuple[str, ...] = (
    "avg_shots_on_goal",
    "avg_possession",
    "avg_corners",
    "avg_yellow_cards",
    "avg_total_shots",
    "avg_xg",
    "avg_pass_accuracy",
)

# Differential feature bases (computed for each window).
_DIFF_BASES: Tuple[str, ...] = (
    "points_per_game",
    "goal_diff",
    "over25_rate",
    "btts_rate",
)

# Head-to-head feature names.
_H2H_FEATURE_NAMES: Tuple[str, ...] = (
    "h2h_matches_played",
    "h2h_home_wins",
    "h2h_draws",
    "h2h_away_wins",
    "h2h_home_win_rate",
    "h2h_avg_total_goals",
    "h2h_home_avg_goals",
    "h2h_away_avg_goals",
)


def _build_feature_names() -> List[str]:
    """Construct the canonical FEATURE_NAMES list.

    Order is contractual — trained models depend on exact position.
    """
    names: List[str] = ["league_id", "season"]

    # Per-window overall form (all matches regardless of venue).
    for window in DEFAULT_WINDOWS:
        for side in ("home", "away"):
            for stat in _FORM_STAT_NAMES:
                names.append(f"{side}_{stat}_last_{window}")

    # Days since last match (window-independent, one per side).
    for side in ("home", "away"):
        names.append(f"{side}_days_since_last_match")

    # Venue-specific form (window=5 only — keeps feature count manageable).
    for side in ("home", "away"):
        for stat in _FORM_STAT_NAMES:
            names.append(f"{side}_venue_{stat}_last_5")
        names.append(f"{side}_venue_days_since_last_match")

    # Streak features.
    for side in ("home", "away"):
        for streak in ("wins", "draws", "losses"):
            names.append(f"{side}_current_streak_{streak}")

    # Exponentially-weighted goal diff.
    for side in ("home", "away"):
        names.append(f"{side}_exp_decay_goal_diff")

    # Match statistics (window=5 only).
    for side in ("home", "away"):
        for stat in _MATCH_STAT_NAMES:
            names.append(f"{side}_{stat}_last_5")

    # Differentials per window.
    for window in DEFAULT_WINDOWS:
        for base in _DIFF_BASES:
            names.append(f"diff_{base}_last_{window}")

    # Head-to-head features.
    for h2h_name in _H2H_FEATURE_NAMES:
        names.append(h2h_name)

    # League one-hot encoding.
    for lid in SUPPORTED_LEAGUE_IDS:
        names.append(f"is_league_{lid}")

    # League-normalized goal features.
    for side in ("home", "away"):
        names.append(f"{side}_goals_for_vs_league_avg")
        names.append(f"{side}_goals_against_vs_league_avg")

    return names


FEATURE_NAMES: List[str] = _build_feature_names()

# V1 feature list (102 features, no H2H) for backwards-compatible model loading.
B3_V1_FEATURE_NAMES: List[str] = [
    f for f in FEATURE_NAMES
    if not f.startswith("h2h_")
    and not f.startswith("is_league_")
    and not f.endswith("_vs_league_avg")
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
    10: {
        "class_order": ["home_draw", "home_away", "draw_away"],
        "label_to_int": {"home_draw": 0, "home_away": 1, "draw_away": 2},
        "int_to_label": {"0": "home_draw", "1": "home_away", "2": "draw_away"},
    },
    45: {
        "class_order": ["over", "under"],
        "label_to_int": {"over": 0, "under": 1},
        "int_to_label": {"0": "over", "1": "under"},
    },
    80: {
        "class_order": ["over", "under"],
        "label_to_int": {"over": 0, "under": 1},
        "int_to_label": {"0": "over", "1": "under"},
    },
    31: {
        "class_order": ["home_cover", "away_cover"],
        "label_to_int": {"home_cover": 0, "away_cover": 1},
        "int_to_label": {"0": "home_cover", "1": "away_cover"},
    },
}
