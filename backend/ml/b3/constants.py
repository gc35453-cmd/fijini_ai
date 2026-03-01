from __future__ import annotations

from typing import Dict, List, Tuple

SCHEMA_VERSION = "b3_v1"
DEFAULT_WINDOWS: Tuple[int, ...] = (5, 10)
NO_HISTORY_DAYS_SINCE_LAST_MATCH = 999.0

TARGET_MARKET_IDS: Tuple[int, ...] = (1, 5, 8)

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

    return names


FEATURE_NAMES: List[str] = _build_feature_names()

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
