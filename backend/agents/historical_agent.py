# backend/agents/historical_agent.py
"""HistoricalAgent — Head-to-Head (H2H) analysis for Round 1a.

Queries fixtures_results for past meetings between the two teams,
computes a prediction based on historical home-win rate, and scales
confidence by sample size.
"""
from __future__ import annotations

import sqlite3
from typing import Dict, List, Optional, Tuple

from backend.agents.schemas import AgentAnalysis, AgentRole, MarketType


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Minimum H2H meetings required to produce an analysis.
MIN_H2H_MATCHES = 2

# Sample-size thresholds for confidence scaling.
HIGH_CONFIDENCE_THRESHOLD = 5   # >= 5 H2H matches → high confidence
MED_CONFIDENCE_THRESHOLD = 3    # >= 3 → medium confidence

# Confidence levels.
CONFIDENCE_HIGH = 0.80
CONFIDENCE_MED = 0.55
CONFIDENCE_LOW = 0.35


# ---------------------------------------------------------------------------
# Data access
# ---------------------------------------------------------------------------

def _get_fixture_info(
    conn: sqlite3.Connection, fixture_id: int,
) -> Optional[Dict]:
    """Get basic fixture info (teams, league)."""
    try:
        row = conn.execute(
            "SELECT home_team, away_team, league_id FROM fixtures_results "
            "WHERE fixture_id = ?",
            (fixture_id,),
        ).fetchone()
        if row:
            return {"home_team": row[0], "away_team": row[1], "league_id": int(row[2])}
    except sqlite3.OperationalError:
        pass
    return None


def _load_h2h_matches(
    conn: sqlite3.Connection,
    home_team: str,
    away_team: str,
    before_fixture_id: int,
    limit: int = 20,
) -> List[Dict]:
    """Load historical H2H results between two teams (either order).

    Returns matches ordered by kickoff (most recent first), limited to
    finished matches before the target fixture.
    """
    try:
        rows = conn.execute(
            """
            SELECT
                fixture_id,
                home_team,
                away_team,
                goals_home,
                goals_away,
                league_id,
                kickoff_utc
            FROM fixtures_results
            WHERE UPPER(status) = 'FT'
              AND fixture_id < ?
              AND (
                  (LOWER(home_team) = LOWER(?) AND LOWER(away_team) = LOWER(?))
                  OR
                  (LOWER(home_team) = LOWER(?) AND LOWER(away_team) = LOWER(?))
              )
            ORDER BY kickoff_utc DESC, fixture_id DESC
            LIMIT ?
            """,
            (before_fixture_id, home_team, away_team, away_team, home_team, limit),
        ).fetchall()
    except sqlite3.OperationalError:
        return []

    result = []
    for r in rows:
        result.append({
            "fixture_id": r[0],
            "home_team": r[1],
            "away_team": r[2],
            "goals_home": r[3],
            "goals_away": r[4],
            "league_id": r[5],
            "kickoff_utc": r[6],
        })
    return result


# ---------------------------------------------------------------------------
# H2H analysis logic
# ---------------------------------------------------------------------------

def _compute_h2h_stats(
    matches: List[Dict],
    target_home: str,
    target_away: str,
) -> Dict[str, float]:
    """Compute H2H statistics from the perspective of target_home vs target_away.

    Returns dict with: home_wins, away_wins, draws, total, avg_goals,
    home_win_rate, away_win_rate, draw_rate, btts_rate, over25_rate.
    """
    home_wins = 0
    away_wins = 0
    draws = 0
    total_goals = 0
    btts_count = 0
    over25_count = 0

    for m in matches:
        gh = m["goals_home"] or 0
        ga = m["goals_away"] or 0
        total_goals += gh + ga

        # Determine result from target_home's perspective.
        if m["home_team"].lower() == target_home.lower():
            # Match played with same home/away orientation.
            if gh > ga:
                home_wins += 1
            elif ga > gh:
                away_wins += 1
            else:
                draws += 1
            # BTTS and O/U from actual orientation.
            if gh > 0 and ga > 0:
                btts_count += 1
            if gh + ga > 2:
                over25_count += 1
        else:
            # Reversed — target_home was away in this match.
            if ga > gh:
                home_wins += 1  # target_home won as away
            elif gh > ga:
                away_wins += 1  # target_away won as home
            else:
                draws += 1
            if gh > 0 and ga > 0:
                btts_count += 1
            if gh + ga > 2:
                over25_count += 1

    n = len(matches)
    return {
        "home_wins": home_wins,
        "away_wins": away_wins,
        "draws": draws,
        "total": n,
        "avg_goals": total_goals / n if n else 0.0,
        "home_win_rate": home_wins / n if n else 0.0,
        "away_win_rate": away_wins / n if n else 0.0,
        "draw_rate": draws / n if n else 0.0,
        "btts_rate": btts_count / n if n else 0.0,
        "over25_rate": over25_count / n if n else 0.0,
    }


def _h2h_prediction(
    stats: Dict[str, float],
    market_id: MarketType,
) -> float:
    """Derive a prediction from H2H stats for the given market."""
    if market_id == MarketType.MATCH_WINNER:
        return stats["home_win_rate"]
    elif market_id == MarketType.OVER_UNDER_25:
        return stats["over25_rate"]
    elif market_id == MarketType.BTTS:
        return stats["btts_rate"]
    return 0.5


def _sample_confidence(n_matches: int) -> float:
    """Scale confidence by sample size."""
    if n_matches >= HIGH_CONFIDENCE_THRESHOLD:
        return CONFIDENCE_HIGH
    if n_matches >= MED_CONFIDENCE_THRESHOLD:
        return CONFIDENCE_MED
    return CONFIDENCE_LOW


# ---------------------------------------------------------------------------
# HistoricalAgent
# ---------------------------------------------------------------------------

class HistoricalAgent:
    """Quantitative agent that analyses Head-to-Head historical results."""

    ROLE = AgentRole.HISTORICAL

    def analyze(
        self,
        conn: sqlite3.Connection,
        *,
        fixture_id: int,
        market_id: MarketType,
    ) -> Optional[AgentAnalysis]:
        """Produce an AgentAnalysis from H2H history.

        Returns None if insufficient historical data (< MIN_H2H_MATCHES).
        """
        match_id = f"fixture_{fixture_id}"

        fixture = _get_fixture_info(conn, fixture_id)
        if fixture is None:
            return None

        home_team = fixture["home_team"]
        away_team = fixture["away_team"]
        league_id = fixture["league_id"]

        matches = _load_h2h_matches(conn, home_team, away_team, fixture_id)

        if len(matches) < MIN_H2H_MATCHES:
            return None

        stats = _compute_h2h_stats(matches, home_team, away_team)
        prediction = _h2h_prediction(stats, market_id)
        confidence = _sample_confidence(len(matches))

        # Clamp prediction to valid range.
        prediction = max(0.0, min(1.0, prediction))

        return AgentAnalysis(
            agent_id=self.ROLE,
            match_id=match_id,
            market_id=market_id,
            prediction=prediction,
            confidence=confidence,
            metadata={
                "league_id": league_id,
                "h2h_matches": len(matches),
                "h2h_stats": stats,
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
