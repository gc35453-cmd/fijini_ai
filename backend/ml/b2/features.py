from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, Sequence

from backend.ml.b2.constants import NO_HISTORY_DAYS_SINCE_LAST_MATCH


@dataclass(frozen=True)
class TeamViewMatch:
    kickoff_utc_dt: datetime
    goals_for: int
    goals_against: int


def normalize_team_name(value: Any) -> str:
    return " ".join(str(value or "").strip().lower().split())


def parse_kickoff_utc(value: Any) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def kickoff_to_utc_z(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _safe_rate(numerator: float, denominator: int) -> float:
    if denominator <= 0:
        return 0.0
    return float(numerator) / float(denominator)


def build_team_window_features(
    history: Sequence[TeamViewMatch],
    *,
    current_kickoff_utc_dt: datetime,
    last_n: int,
) -> Dict[str, float]:
    if last_n <= 0:
        raise ValueError("last_n must be > 0")

    window = list(history[-last_n:])
    n = len(window)
    if n == 0:
        return {
            "points_per_game_last_n": 0.0,
            "win_rate_last_n": 0.0,
            "draw_rate_last_n": 0.0,
            "loss_rate_last_n": 0.0,
            "avg_goals_for_last_n": 0.0,
            "avg_goals_against_last_n": 0.0,
            "goal_diff_last_n": 0.0,
            "over25_rate_last_n": 0.0,
            "btts_rate_last_n": 0.0,
            "clean_sheet_rate_last_n": 0.0,
            "fail_to_score_rate_last_n": 0.0,
            "days_since_last_match": NO_HISTORY_DAYS_SINCE_LAST_MATCH,
        }

    wins = 0
    draws = 0
    losses = 0
    total_points = 0.0
    total_gf = 0.0
    total_ga = 0.0
    total_goal_diff = 0.0
    total_over25 = 0.0
    total_btts = 0.0
    total_clean_sheet = 0.0
    total_fail_to_score = 0.0

    for match in window:
        gf = int(match.goals_for)
        ga = int(match.goals_against)
        total_gf += float(gf)
        total_ga += float(ga)
        total_goal_diff += float(gf - ga)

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
            total_clean_sheet += 1.0
        if gf == 0:
            total_fail_to_score += 1.0

    last_match_dt = window[-1].kickoff_utc_dt
    days_since = max(
        0.0,
        float((current_kickoff_utc_dt - last_match_dt).total_seconds()) / 86400.0,
    )

    return {
        "points_per_game_last_n": _safe_rate(total_points, n),
        "win_rate_last_n": _safe_rate(float(wins), n),
        "draw_rate_last_n": _safe_rate(float(draws), n),
        "loss_rate_last_n": _safe_rate(float(losses), n),
        "avg_goals_for_last_n": _safe_rate(total_gf, n),
        "avg_goals_against_last_n": _safe_rate(total_ga, n),
        "goal_diff_last_n": _safe_rate(total_goal_diff, n),
        "over25_rate_last_n": _safe_rate(total_over25, n),
        "btts_rate_last_n": _safe_rate(total_btts, n),
        "clean_sheet_rate_last_n": _safe_rate(total_clean_sheet, n),
        "fail_to_score_rate_last_n": _safe_rate(total_fail_to_score, n),
        "days_since_last_match": days_since,
    }

