from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, Optional, Sequence

from backend.ml.b3.constants import NO_HISTORY_DAYS_SINCE_LAST_MATCH


@dataclass(frozen=True)
class TeamViewMatch:
    """A single historical match from one team's perspective."""

    kickoff_utc_dt: datetime
    goals_for: int
    goals_against: int
    is_home: bool
    # Optional match statistics (None when fixture_statistics not available).
    shots_on_goal: Optional[int] = field(default=None)
    possession: Optional[float] = field(default=None)
    corner_kicks: Optional[int] = field(default=None)
    yellow_cards: Optional[int] = field(default=None)
    total_shots: Optional[int] = field(default=None)
    expected_goals: Optional[float] = field(default=None)
    pass_accuracy: Optional[float] = field(default=None)
    # Opponent stats (for conceded/dominance features).
    opp_corner_kicks: Optional[int] = field(default=None)
    opp_yellow_cards: Optional[int] = field(default=None)


# -- Re-export shared helpers from b2 (they are data-format utilities). ------
from backend.ml.b2.features import (  # noqa: E402
    kickoff_to_utc_z,
    normalize_team_name,
    parse_kickoff_utc,
)

__all__ = [
    "TeamViewMatch",
    "normalize_team_name",
    "parse_kickoff_utc",
    "kickoff_to_utc_z",
    "build_team_window_features",
    "build_venue_form_features",
    "build_streak_features",
    "build_exp_decay_goal_diff",
    "build_team_stats_window_features",
    "build_corner_card_features",
    "build_h2h_features",
]


def _safe_rate(numerator: float, denominator: int) -> float:
    if denominator <= 0:
        return 0.0
    return float(numerator) / float(denominator)


# ---------------------------------------------------------------------------
# Core form features (parametric window).
# ---------------------------------------------------------------------------

def build_team_window_features(
    history: Sequence[TeamViewMatch],
    *,
    current_kickoff_utc_dt: datetime,
    last_n: int,
) -> Dict[str, float]:
    """Compute rolling form stats over the last *last_n* matches.

    Returns dict with keys like ``points_per_game_last_{N}``, etc.
    """
    if last_n <= 0:
        raise ValueError("last_n must be > 0")

    suffix = f"_last_{last_n}"
    window = list(history[-last_n:])
    n = len(window)

    if n == 0:
        out: Dict[str, float] = {}
        for stat in (
            "points_per_game", "win_rate", "draw_rate", "loss_rate",
            "avg_goals_for", "avg_goals_against", "goal_diff",
            "over25_rate", "btts_rate", "clean_sheet_rate", "fail_to_score_rate",
        ):
            out[f"{stat}{suffix}"] = 0.0
        return out

    wins = draws = losses = 0
    total_points = total_gf = total_ga = total_goal_diff = 0.0
    total_over25 = total_btts = total_cs = total_fts = 0.0

    for match in window:
        gf, ga = int(match.goals_for), int(match.goals_against)
        total_gf += gf
        total_ga += ga
        total_goal_diff += gf - ga
        if gf > ga:
            wins += 1
            total_points += 3.0
        elif gf == ga:
            draws += 1
            total_points += 1.0
        else:
            losses += 1
        if (gf + ga) >= 3:
            total_over25 += 1.0
        if gf > 0 and ga > 0:
            total_btts += 1.0
        if ga == 0:
            total_cs += 1.0
        if gf == 0:
            total_fts += 1.0

    return {
        f"points_per_game{suffix}": _safe_rate(total_points, n),
        f"win_rate{suffix}": _safe_rate(float(wins), n),
        f"draw_rate{suffix}": _safe_rate(float(draws), n),
        f"loss_rate{suffix}": _safe_rate(float(losses), n),
        f"avg_goals_for{suffix}": _safe_rate(total_gf, n),
        f"avg_goals_against{suffix}": _safe_rate(total_ga, n),
        f"goal_diff{suffix}": _safe_rate(total_goal_diff, n),
        f"over25_rate{suffix}": _safe_rate(total_over25, n),
        f"btts_rate{suffix}": _safe_rate(total_btts, n),
        f"clean_sheet_rate{suffix}": _safe_rate(total_cs, n),
        f"fail_to_score_rate{suffix}": _safe_rate(total_fts, n),
    }


def compute_days_since_last_match(
    history: Sequence[TeamViewMatch],
    *,
    current_kickoff_utc_dt: datetime,
) -> float:
    """Days between the most recent match and the current kickoff."""
    if not history:
        return NO_HISTORY_DAYS_SINCE_LAST_MATCH
    last_match_dt = history[-1].kickoff_utc_dt
    return max(0.0, float((current_kickoff_utc_dt - last_match_dt).total_seconds()) / 86400.0)


def compute_matches_last_n_days(
    history: Sequence[TeamViewMatch],
    *,
    current_kickoff_utc_dt: datetime,
    days: int = 14,
) -> float:
    """Count matches played in the last *days* before current kickoff."""
    from datetime import timedelta

    cutoff = current_kickoff_utc_dt - timedelta(days=days)
    return float(sum(1 for m in history if cutoff <= m.kickoff_utc_dt < current_kickoff_utc_dt))


# ---------------------------------------------------------------------------
# Venue-specific form.
# ---------------------------------------------------------------------------

def build_venue_form_features(
    history: Sequence[TeamViewMatch],
    *,
    current_kickoff_utc_dt: datetime,
    last_n: int,
    venue_home: bool,
) -> Dict[str, float]:
    """Form stats computed only on matches played at the specified venue.

    Returns keys prefixed with ``venue_`` and suffixed with ``_last_{N}``.
    """
    venue_history = [m for m in history if m.is_home == venue_home]
    raw = build_team_window_features(
        venue_history,
        current_kickoff_utc_dt=current_kickoff_utc_dt,
        last_n=last_n,
    )
    # Re-key with venue_ prefix.
    out: Dict[str, float] = {}
    for key, value in raw.items():
        out[f"venue_{key}"] = value

    # Venue-specific days since last match at that venue.
    if venue_history:
        days = max(0.0, float((current_kickoff_utc_dt - venue_history[-1].kickoff_utc_dt).total_seconds()) / 86400.0)
    else:
        days = NO_HISTORY_DAYS_SINCE_LAST_MATCH
    # Replace the suffix to match constant naming.
    out[f"venue_days_since_last_match"] = days
    return out


# ---------------------------------------------------------------------------
# Streak features.
# ---------------------------------------------------------------------------

def build_streak_features(history: Sequence[TeamViewMatch]) -> Dict[str, float]:
    """Count consecutive wins / draws / losses from the most recent match backwards."""
    streak_wins = 0
    streak_draws = 0
    streak_losses = 0

    if not history:
        return {
            "current_streak_wins": 0.0,
            "current_streak_draws": 0.0,
            "current_streak_losses": 0.0,
        }

    # Determine the current streak type from the last match.
    last = history[-1]
    gf, ga = int(last.goals_for), int(last.goals_against)
    if gf > ga:
        streak_type = "win"
    elif gf == ga:
        streak_type = "draw"
    else:
        streak_type = "loss"

    # Walk backwards counting consecutive same-type results.
    for match in reversed(history):
        gf, ga = int(match.goals_for), int(match.goals_against)
        if gf > ga:
            result = "win"
        elif gf == ga:
            result = "draw"
        else:
            result = "loss"

        if result != streak_type:
            break

        if streak_type == "win":
            streak_wins += 1
        elif streak_type == "draw":
            streak_draws += 1
        else:
            streak_losses += 1

    return {
        "current_streak_wins": float(streak_wins),
        "current_streak_draws": float(streak_draws),
        "current_streak_losses": float(streak_losses),
    }


# ---------------------------------------------------------------------------
# Exponentially-weighted goal difference.
# ---------------------------------------------------------------------------

def build_exp_decay_goal_diff(
    history: Sequence[TeamViewMatch],
    *,
    half_life_matches: int = 5,
) -> float:
    """Weighted goal difference where recent matches count more.

    ``weight_i = exp(-lambda * i)`` where ``lambda = ln(2) / half_life``.
    The index *i* counts from most recent (0) to oldest.
    """
    if not history or half_life_matches <= 0:
        return 0.0

    decay_lambda = math.log(2.0) / float(half_life_matches)
    total_weighted = 0.0
    total_weight = 0.0

    for i, match in enumerate(reversed(history)):
        weight = math.exp(-decay_lambda * float(i))
        diff = float(int(match.goals_for) - int(match.goals_against))
        total_weighted += weight * diff
        total_weight += weight

    if total_weight <= 0.0:
        return 0.0
    return total_weighted / total_weight


# ---------------------------------------------------------------------------
# Match statistics features.
# ---------------------------------------------------------------------------

def build_team_stats_window_features(
    history: Sequence[TeamViewMatch],
    *,
    last_n: int,
) -> Dict[str, float]:
    """Average match statistics over the last *last_n* matches.

    Gracefully handles ``None`` values by excluding them from the average.
    Returns keys like ``avg_shots_on_goal_last_{N}``.
    """
    suffix = f"_last_{last_n}"
    stat_fields = (
        ("shots_on_goal", "avg_shots_on_goal"),
        ("possession", "avg_possession"),
        ("corner_kicks", "avg_corners"),
        ("yellow_cards", "avg_yellow_cards"),
        ("total_shots", "avg_total_shots"),
        ("expected_goals", "avg_xg"),
        ("pass_accuracy", "avg_pass_accuracy"),
    )

    window = list(history[-last_n:])
    out: Dict[str, float] = {}

    for attr_name, feature_name in stat_fields:
        values = [
            float(getattr(m, attr_name))
            for m in window
            if getattr(m, attr_name, None) is not None
        ]
        out[f"{feature_name}{suffix}"] = (sum(values) / len(values)) if values else 0.0

    return out


def build_corner_card_features(
    history: Sequence[TeamViewMatch],
    *,
    last_n: int,
) -> Dict[str, float]:
    """Corner/card-specific features: conceded averages and dominance ratios.

    Requires ``opp_corner_kicks`` / ``opp_yellow_cards`` on TeamViewMatch.
    Returns keys like ``avg_corners_conceded_last_{N}``, ``corner_dominance_last_{N}``.
    """
    suffix = f"_last_{last_n}"
    window = list(history[-last_n:])
    out: Dict[str, float] = {}

    # Corners conceded (opponent's corners in matches where this team played).
    opp_corner_vals = [
        float(m.opp_corner_kicks) for m in window
        if m.opp_corner_kicks is not None
    ]
    out[f"avg_corners_conceded{suffix}"] = (
        (sum(opp_corner_vals) / len(opp_corner_vals)) if opp_corner_vals else 0.0
    )

    # Corner dominance: own / (own + opponent). 0.5 = neutral.
    own_corners = [float(m.corner_kicks) for m in window if m.corner_kicks is not None]
    if own_corners and opp_corner_vals and len(own_corners) == len(opp_corner_vals):
        total_own = sum(own_corners)
        total_opp = sum(opp_corner_vals)
        denom = total_own + total_opp
        out[f"corner_dominance{suffix}"] = (total_own / denom) if denom > 0 else 0.5
    else:
        out[f"corner_dominance{suffix}"] = 0.5

    # Cards conceded (opponent's yellow cards).
    opp_card_vals = [
        float(m.opp_yellow_cards) for m in window
        if m.opp_yellow_cards is not None
    ]
    out[f"avg_cards_conceded{suffix}"] = (
        (sum(opp_card_vals) / len(opp_card_vals)) if opp_card_vals else 0.0
    )

    return out


# ---------------------------------------------------------------------------
# Head-to-head features.
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class H2HFixtureRecord:
    """A historical fixture for H2H analysis."""

    home_team_key: str
    away_team_key: str
    goals_home: int
    goals_away: int
    kickoff_utc_dt: datetime


def build_h2h_features(
    fixture_history: Sequence[H2HFixtureRecord],
    *,
    home_team_key: str,
    away_team_key: str,
    current_kickoff_utc_dt: datetime,
    last_n: int = 5,
) -> Dict[str, float]:
    """Build H2H features from recent meetings between home and away teams.

    Filters ``fixture_history`` to matches involving both teams (regardless
    of who was home/away), takes the most recent ``last_n`` before
    ``current_kickoff_utc_dt``, and computes:

    - h2h_matches_played
    - h2h_home_wins (wins for the current home team)
    - h2h_draws
    - h2h_away_wins (wins for the current away team)
    - h2h_home_win_rate
    - h2h_avg_total_goals
    - h2h_home_avg_goals (avg goals for current home team)
    - h2h_away_avg_goals (avg goals for current away team)

    All default to 0.0 when no H2H history exists.
    """
    defaults: Dict[str, float] = {
        "h2h_matches_played": 0.0,
        "h2h_home_wins": 0.0,
        "h2h_draws": 0.0,
        "h2h_away_wins": 0.0,
        "h2h_home_win_rate": 0.0,
        "h2h_avg_total_goals": 0.0,
        "h2h_home_avg_goals": 0.0,
        "h2h_away_avg_goals": 0.0,
    }

    pair = {home_team_key, away_team_key}

    # Filter to meetings between these two teams, strictly before current fixture.
    meetings = [
        f for f in fixture_history
        if {f.home_team_key, f.away_team_key} == pair
        and f.kickoff_utc_dt < current_kickoff_utc_dt
    ]

    if not meetings:
        return defaults

    # Take last N most recent.
    meetings.sort(key=lambda f: f.kickoff_utc_dt)
    recent = meetings[-last_n:]

    n = len(recent)
    home_wins = 0
    draws = 0
    away_wins = 0
    total_goals = 0.0
    home_goals = 0.0
    away_goals = 0.0

    for m in recent:
        # Determine goals from perspective of current home/away teams.
        if m.home_team_key == home_team_key:
            g_home = int(m.goals_home)
            g_away = int(m.goals_away)
        else:
            # The current "home" team was actually away in this historical match.
            g_home = int(m.goals_away)
            g_away = int(m.goals_home)

        home_goals += g_home
        away_goals += g_away
        total_goals += g_home + g_away

        if g_home > g_away:
            home_wins += 1
        elif g_home == g_away:
            draws += 1
        else:
            away_wins += 1

    # Scale rate-based features by sample-size confidence so that 1 match
    # counts less than 5.  Factor = min(1, sqrt(n) / sqrt(last_n)).
    confidence = min(1.0, math.sqrt(n) / math.sqrt(last_n)) if last_n > 0 else 0.0

    return {
        "h2h_matches_played": float(n),
        "h2h_home_wins": float(home_wins),
        "h2h_draws": float(draws),
        "h2h_away_wins": float(away_wins),
        "h2h_home_win_rate": _safe_rate(float(home_wins), n) * confidence,
        "h2h_avg_total_goals": _safe_rate(total_goals, n) * confidence,
        "h2h_home_avg_goals": _safe_rate(home_goals, n) * confidence,
        "h2h_away_avg_goals": _safe_rate(away_goals, n) * confidence,
    }
