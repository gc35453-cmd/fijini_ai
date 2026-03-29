# backend/agents/market_agent.py
"""MarketAgent — analyses odds to derive implied probabilities.

Calculates implied probability from decimal odds, deduces overround,
and detects market anomalies when implied probabilities diverge from
historical league averages.
"""
from __future__ import annotations

import sqlite3
from typing import Dict, List, Optional, Tuple

from backend.agents.schemas import AgentAnalysis, AgentRole, MarketType
from backend.devig import power_devig


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Default home/draw/away implied probabilities by league (historical averages).
# Used as baseline when insufficient historical data is available.
LEAGUE_BASELINE_PROBS: Dict[int, Dict[str, float]] = {
    78:  {"home": 0.44, "draw": 0.26, "away": 0.30},  # Bundesliga
    39:  {"home": 0.46, "draw": 0.24, "away": 0.30},  # Premier League
    140: {"home": 0.47, "draw": 0.25, "away": 0.28},  # La Liga
    135: {"home": 0.45, "draw": 0.27, "away": 0.28},  # Serie A
    88:  {"home": 0.43, "draw": 0.25, "away": 0.32},  # Eredivisie
    61:  {"home": 0.46, "draw": 0.24, "away": 0.30},  # Ligue 1
    71:  {"home": 0.48, "draw": 0.24, "away": 0.28},  # Brasileirão
    203: {"home": 0.46, "draw": 0.23, "away": 0.31},  # Süper Lig
    94:  {"home": 0.46, "draw": 0.24, "away": 0.30},  # Primeira Liga
}

# Default for unknown leagues.
DEFAULT_BASELINE = {"home": 0.45, "draw": 0.26, "away": 0.29}

# O/U 2.5 and BTTS baseline probabilities.
MARKET_BASELINES: Dict[int, float] = {
    5: 0.52,   # P(over 2.5) historical average across top 5 leagues
    8: 0.50,   # P(BTTS yes)
}

# Divergence threshold from league baseline to trigger anomaly.
ANOMALY_DIVERGENCE_THRESHOLD = 0.15


# ---------------------------------------------------------------------------
# Data access
# ---------------------------------------------------------------------------

def _load_fixture_odds(
    conn: sqlite3.Connection,
    fixture_id: int,
    market_id: int,
) -> List[Dict]:
    """Load latest odds snapshots for a fixture + market from all bookmakers."""
    try:
        rows = conn.execute(
            """
            SELECT
                selection_key,
                bookmaker_id,
                odds,
                is_closing
            FROM odds_snapshots
            WHERE fixture_id = ?
              AND market_id = ?
              AND (market_id <> 5 OR (line IS NOT NULL AND ABS(line - 2.5) < 1e-9))
            ORDER BY captured_at_utc DESC, id DESC
            """,
            (fixture_id, market_id),
        ).fetchall()
    except sqlite3.OperationalError:
        return []

    # Deduplicate: keep latest per (selection_key, bookmaker_id).
    seen = set()
    result = []
    for r in rows:
        key = (r[0], r[1])
        if key not in seen:
            seen.add(key)
            result.append({
                "selection_key": r[0],
                "bookmaker_id": r[1],
                "odds": float(r[2]),
                "is_closing": bool(r[3]),
            })
    return result


def _resolve_league_id(conn: sqlite3.Connection, fixture_id: int) -> Optional[int]:
    """Look up league_id for a fixture."""
    try:
        row = conn.execute(
            "SELECT league_id FROM fixtures_results WHERE fixture_id = ?",
            (fixture_id,),
        ).fetchone()
        return int(row[0]) if row else None
    except sqlite3.OperationalError:
        return None


# ---------------------------------------------------------------------------
# Probability calculation
# ---------------------------------------------------------------------------

def _compute_implied_probs(
    odds_rows: List[Dict],
) -> Tuple[Dict[str, float], float]:
    """Compute devigged implied probabilities from odds.

    Returns (prob_by_selection, overround).
    """
    # Average odds per selection across bookmakers.
    odds_by_sel: Dict[str, List[float]] = {}
    for row in odds_rows:
        sel = row["selection_key"]
        odds_by_sel.setdefault(sel, []).append(row["odds"])

    avg_odds: Dict[str, float] = {
        sel: sum(vals) / len(vals) for sel, vals in odds_by_sel.items()
    }

    # Implied probabilities (raw).
    implied: Dict[str, float] = {}
    for sel, odds in avg_odds.items():
        if odds > 0:
            implied[sel] = 1.0 / odds

    # Overround (sum of implied probabilities).
    overround = sum(implied.values()) if implied else 1.0

    # Devigged probabilities via Power Method (corrects for FLB).
    devig = power_devig(implied) if implied else {}

    return devig, overround


def _market_prediction(
    devig_probs: Dict[str, float],
    market_id: MarketType,
) -> float:
    """Extract the primary prediction from devigged probabilities."""
    if market_id == MarketType.MATCH_WINNER:
        return devig_probs.get("home", 0.5)
    elif market_id == MarketType.OVER_UNDER_25:
        return devig_probs.get("over", 0.5)
    elif market_id == MarketType.BTTS:
        return devig_probs.get("yes", 0.5)
    return 0.5


def _detect_market_anomaly(
    devig_probs: Dict[str, float],
    market_id: MarketType,
    league_id: Optional[int],
) -> Optional[str]:
    """Detect if implied probability diverges significantly from league baseline."""
    if market_id == MarketType.MATCH_WINNER:
        baseline = LEAGUE_BASELINE_PROBS.get(league_id or 0, DEFAULT_BASELINE)
        primary_sel = "home"
        baseline_prob = baseline.get(primary_sel, 0.45)
    else:
        primary_sel = "over" if market_id == MarketType.OVER_UNDER_25 else "yes"
        baseline_prob = MARKET_BASELINES.get(int(market_id), 0.50)

    actual_prob = devig_probs.get(primary_sel)
    if actual_prob is None:
        return None

    divergence = abs(actual_prob - baseline_prob)
    if divergence > ANOMALY_DIVERGENCE_THRESHOLD:
        return (
            f"Market anomaly: implied P({primary_sel})={actual_prob:.3f} "
            f"vs league baseline {baseline_prob:.3f} "
            f"(divergence={divergence:.3f} > {ANOMALY_DIVERGENCE_THRESHOLD})"
        )
    return None


# ---------------------------------------------------------------------------
# MarketAgent
# ---------------------------------------------------------------------------

class MarketAgent:
    """Agent that analyses bookmaker odds for implied probabilities."""

    ROLE = AgentRole.MARKET

    def analyze(
        self,
        conn: sqlite3.Connection,
        *,
        fixture_id: int,
        market_id: MarketType,
        decimal_odds: Optional[float] = None,
    ) -> Optional[AgentAnalysis]:
        """Produce an AgentAnalysis from odds data.

        Parameters
        ----------
        conn : sqlite3.Connection
            Database connection.
        fixture_id : int
            Target fixture.
        market_id : MarketType
            Betting market.
        decimal_odds : float, optional
            Execution odds (passed from orchestrator but not used directly
            — we query all bookmakers from the DB for a richer signal).
        """
        match_id = f"fixture_{fixture_id}"
        league_id = _resolve_league_id(conn, fixture_id)

        odds_rows = _load_fixture_odds(conn, fixture_id, int(market_id))

        if not odds_rows:
            # No odds available — fall back to execution odds if provided.
            if decimal_odds is not None and decimal_odds > 1.0:
                implied = 1.0 / decimal_odds
                return AgentAnalysis(
                    agent_id=self.ROLE,
                    match_id=match_id,
                    market_id=market_id,
                    prediction=implied,
                    confidence=0.3,  # low confidence — single odds source
                    metadata={"source": "execution_odds_fallback", "league_id": league_id},
                )
            return None

        devig_probs, overround = _compute_implied_probs(odds_rows)

        if not devig_probs:
            return None

        prediction = _market_prediction(devig_probs, market_id)

        # Confidence: more bookmakers + reasonable overround → higher confidence.
        n_bookmakers = len({r["bookmaker_id"] for r in odds_rows})
        confidence = min(1.0, 0.4 + (n_bookmakers * 0.1))

        # Anomaly detection.
        anomaly_context = _detect_market_anomaly(devig_probs, market_id, league_id)

        return AgentAnalysis(
            agent_id=self.ROLE,
            match_id=match_id,
            market_id=market_id,
            prediction=max(0.0, min(1.0, prediction)),
            confidence=confidence,
            anomaly_flag=anomaly_context is not None,
            anomaly_context=anomaly_context,
            metadata={
                "league_id": league_id,
                "devig_probs": devig_probs,
                "overround": round(overround, 4),
                "n_bookmakers": n_bookmakers,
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
