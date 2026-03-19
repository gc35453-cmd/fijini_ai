# backend/agents/tactical_agent.py
"""TacticalAgent — analyses recent match statistics (xG, shots, possession).

Uses fixture_statistics data to build a tactically-informed prediction.
Detects xG-gol divergence as an anomaly signal (underperforming xG).
"""
from __future__ import annotations

import sqlite3
from typing import Dict, List, Optional, Tuple

from backend.agents.schemas import AgentAnalysis, AgentRole, MarketType


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Minimum recent matches required for a reliable tactical assessment.
MIN_RECENT_MATCHES = 3

# Window of recent matches to consider.
TACTICAL_WINDOW = 5

# xG divergence threshold: if |actual_goals - xG| > threshold, flag anomaly.
XG_DIVERGENCE_THRESHOLD = 0.4


# ---------------------------------------------------------------------------
# Data access
# ---------------------------------------------------------------------------

def _load_recent_team_stats(
    conn: sqlite3.Connection,
    team_name: str,
    league_id: int,
    before_fixture_id: int,
    limit: int = TACTICAL_WINDOW,
) -> List[Dict]:
    """Load recent fixture statistics for a team in a given league.

    Returns a list of dicts with stats columns, most recent first.
    """
    try:
        rows = conn.execute(
            """
            SELECT
                fs.fixture_id,
                fs.team_name,
                fs.shots_on_goal,
                fs.total_shots,
                fs.ball_possession,
                fs.corner_kicks,
                fs.yellow_cards,
                fs.expected_goals,
                fs.pass_accuracy,
                fr.goals_home,
                fr.goals_away,
                fr.home_team,
                fr.away_team
            FROM fixture_statistics fs
            JOIN fixtures_results fr ON fs.fixture_id = fr.fixture_id
            WHERE UPPER(fr.status) = 'FT'
              AND fr.league_id = ?
              AND fs.fixture_id < ?
              AND LOWER(fs.team_name) = LOWER(?)
            ORDER BY fr.kickoff_utc DESC, fs.fixture_id DESC
            LIMIT ?
            """,
            (league_id, before_fixture_id, team_name, limit),
        ).fetchall()
    except sqlite3.OperationalError:
        return []

    result = []
    for r in rows:
        result.append({
            "fixture_id": r[0],
            "team_name": r[1],
            "shots_on_goal": r[2],
            "total_shots": r[3],
            "ball_possession": r[4],
            "corner_kicks": r[5],
            "yellow_cards": r[6],
            "expected_goals": r[7],
            "pass_accuracy": r[8],
            "goals_home": r[9],
            "goals_away": r[10],
            "home_team": r[11],
            "away_team": r[12],
        })
    return result


def _get_fixture_info(
    conn: sqlite3.Connection, fixture_id: int,
) -> Optional[Dict]:
    """Get basic fixture info (teams, league)."""
    try:
        row = conn.execute(
            "SELECT home_team, away_team, league_id FROM fixtures_results WHERE fixture_id = ?",
            (fixture_id,),
        ).fetchone()
        if row:
            return {"home_team": row[0], "away_team": row[1], "league_id": int(row[2])}
    except sqlite3.OperationalError:
        pass
    return None


# ---------------------------------------------------------------------------
# Heuristics
# ---------------------------------------------------------------------------

def _avg(values: List[Optional[float]]) -> float:
    """Average of non-None values, or 0.0 if empty."""
    clean = [v for v in values if v is not None]
    return sum(clean) / len(clean) if clean else 0.0


def _actual_goals_for_team(stat: Dict) -> float:
    """Extract actual goals scored by this team in a given match."""
    if stat["team_name"].lower() == str(stat.get("home_team", "")).lower():
        return float(stat.get("goals_home") or 0)
    return float(stat.get("goals_away") or 0)


def _compute_tactical_prediction(
    home_stats: List[Dict],
    away_stats: List[Dict],
    market_id: MarketType,
) -> Tuple[float, float]:
    """Compute a probability from tactical stats.

    Returns (prediction, confidence).
    """
    home_xg = _avg([s.get("expected_goals") for s in home_stats])
    away_xg = _avg([s.get("expected_goals") for s in away_stats])
    home_sog = _avg([s.get("shots_on_goal") for s in home_stats])
    away_sog = _avg([s.get("shots_on_goal") for s in away_stats])
    home_poss = _avg([s.get("ball_possession") for s in home_stats])
    away_poss = _avg([s.get("ball_possession") for s in away_stats])

    # Composite tactical strength: weighted combination.
    # xG is the most predictive, shots_on_goal secondary, possession tertiary.
    home_strength = (home_xg * 0.5) + (home_sog * 0.03) + (home_poss * 0.005)
    away_strength = (away_xg * 0.5) + (away_sog * 0.03) + (away_poss * 0.005)

    total = home_strength + away_strength
    if total == 0:
        return 0.5, 0.3  # no data → low confidence uniform

    if market_id == MarketType.MATCH_WINNER:
        # P(home win) approximation.
        prediction = home_strength / total
    elif market_id == MarketType.OVER_UNDER_25:
        # P(over 2.5) ~ higher combined xG → higher probability.
        combined_xg = home_xg + away_xg
        prediction = min(1.0, max(0.0, combined_xg / 5.0))  # scale: 5 xG → ~100%
    elif market_id == MarketType.BTTS:
        # P(BTTS) ~ both teams have decent xG.
        min_xg = min(home_xg, away_xg)
        prediction = min(1.0, max(0.0, min_xg / 1.5))  # scale: 1.5 xG each → ~100%
    else:
        prediction = 0.5

    # Confidence based on data quality.
    data_points = len(home_stats) + len(away_stats)
    max_points = TACTICAL_WINDOW * 2
    confidence = min(1.0, (data_points / max_points) * 0.8 + 0.2)

    return max(0.0, min(1.0, prediction)), confidence


def _detect_xg_anomaly(
    stats: List[Dict], team_label: str,
) -> Optional[str]:
    """Detect if a team is significantly underperforming its xG."""
    xg_values = [s.get("expected_goals") for s in stats if s.get("expected_goals") is not None]
    if len(xg_values) < MIN_RECENT_MATCHES:
        return None

    avg_xg = sum(xg_values) / len(xg_values)
    actual_goals = [_actual_goals_for_team(s) for s in stats]
    avg_actual = sum(actual_goals) / len(actual_goals) if actual_goals else 0.0

    divergence = avg_xg - avg_actual
    if divergence > XG_DIVERGENCE_THRESHOLD:
        return (
            f"{team_label} underperforming xG: "
            f"avg_xg={avg_xg:.2f} vs avg_goals={avg_actual:.2f} "
            f"(divergence={divergence:+.2f})"
        )
    return None


# ---------------------------------------------------------------------------
# TacticalAgent
# ---------------------------------------------------------------------------

class TacticalAgent:
    """Quantitative agent backed by match statistics (xG, shots, possession)."""

    ROLE = AgentRole.TACTICAL

    def analyze(
        self,
        conn: sqlite3.Connection,
        *,
        fixture_id: int,
        market_id: MarketType,
    ) -> Optional[AgentAnalysis]:
        """Produce an AgentAnalysis from recent tactical stats."""
        match_id = f"fixture_{fixture_id}"

        fixture = _get_fixture_info(conn, fixture_id)
        if fixture is None:
            return None

        league_id = fixture["league_id"]
        home_team = fixture["home_team"]
        away_team = fixture["away_team"]

        home_stats = _load_recent_team_stats(conn, home_team, league_id, fixture_id)
        away_stats = _load_recent_team_stats(conn, away_team, league_id, fixture_id)

        if len(home_stats) < MIN_RECENT_MATCHES and len(away_stats) < MIN_RECENT_MATCHES:
            return None

        prediction, confidence = _compute_tactical_prediction(
            home_stats, away_stats, market_id,
        )

        # Anomaly detection: xG divergence.
        anomaly_flag = False
        anomaly_context = None
        for team_stats, label in [(home_stats, "Home"), (away_stats, "Away")]:
            anomaly = _detect_xg_anomaly(team_stats, label)
            if anomaly is not None:
                anomaly_flag = True
                anomaly_context = anomaly
                break  # report first anomaly found

        return AgentAnalysis(
            agent_id=self.ROLE,
            match_id=match_id,
            market_id=market_id,
            prediction=prediction,
            confidence=confidence,
            anomaly_flag=anomaly_flag,
            anomaly_context=anomaly_context,
            metadata={
                "league_id": league_id,
                "home_matches": len(home_stats),
                "away_matches": len(away_stats),
                "home_avg_xg": _avg([s.get("expected_goals") for s in home_stats]),
                "away_avg_xg": _avg([s.get("expected_goals") for s in away_stats]),
            },
        )

    async def analyze_async(
        self,
        conn: sqlite3.Connection,
        *,
        fixture_id: int,
        market_id: MarketType,
    ) -> Optional[AgentAnalysis]:
        """Async wrapper for use with asyncio.gather."""
        return self.analyze(conn, fixture_id=fixture_id, market_id=market_id)
