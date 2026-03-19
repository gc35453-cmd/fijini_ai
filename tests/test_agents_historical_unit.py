# tests/test_agents_historical_unit.py
"""Unit tests for HistoricalAgent (H2H analysis).

Validates:
- H2H statistics computation (wins, draws, goals, BTTS, O/U 2.5)
- Reversed fixture orientation handling
- Sample-size based confidence scaling
- Minimum match threshold
- Market-specific predictions
- Orchestrator integration with 4 agents
"""
import sqlite3
from unittest.mock import AsyncMock, MagicMock

import pytest

from backend.agents.historical_agent import (
    CONFIDENCE_HIGH,
    CONFIDENCE_LOW,
    CONFIDENCE_MED,
    HIGH_CONFIDENCE_THRESHOLD,
    MIN_H2H_MATCHES,
    HistoricalAgent,
    _compute_h2h_stats,
    _h2h_prediction,
    _sample_confidence,
)
from backend.agents.orchestrator import DebateOrchestrator
from backend.agents.schemas import (
    AgentAnalysis,
    AgentRole,
    AgentTrackRecord,
    ConsensusResult,
    MarketType,
    NoBetSignal,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _create_h2h_db(matches=None):
    """Create an in-memory SQLite DB with fixtures_results for H2H tests."""
    conn = sqlite3.connect(":memory:")
    conn.execute("""
        CREATE TABLE fixtures_results (
            fixture_id INTEGER PRIMARY KEY,
            league_id INTEGER NOT NULL,
            season INTEGER NOT NULL,
            kickoff_utc TEXT NOT NULL,
            home_team TEXT NOT NULL,
            away_team TEXT NOT NULL,
            status TEXT NOT NULL,
            goals_home INTEGER,
            goals_away INTEGER,
            updated_at_utc TEXT NOT NULL
        )
    """)

    # Target fixture (not yet played).
    conn.execute(
        "INSERT INTO fixtures_results VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (1000, 78, 2025, "2026-03-15T20:00:00Z", "Bayern Munich", "Dortmund",
         "NS", None, None, "2026-03-13T00:00:00Z"),
    )

    if matches is None:
        # Default H2H history: 6 matches.
        matches = [
            # Bayern home wins
            (100, 78, 2024, "2024-01-10T20:00:00Z", "Bayern Munich", "Dortmund",
             "FT", 3, 1, "2024-01-10T22:00:00Z"),
            (101, 78, 2024, "2024-04-15T20:00:00Z", "Bayern Munich", "Dortmund",
             "FT", 2, 0, "2024-04-15T22:00:00Z"),
            # Dortmund home (reversed), Bayern wins as away
            (102, 78, 2024, "2024-08-20T20:00:00Z", "Dortmund", "Bayern Munich",
             "FT", 1, 2, "2024-08-20T22:00:00Z"),
            # Draw
            (103, 78, 2023, "2023-11-10T20:00:00Z", "Bayern Munich", "Dortmund",
             "FT", 1, 1, "2023-11-10T22:00:00Z"),
            # Dortmund wins (at home, which means "away" from Bayern perspective)
            (104, 78, 2023, "2023-05-05T20:00:00Z", "Dortmund", "Bayern Munich",
             "FT", 3, 0, "2023-05-05T22:00:00Z"),
            # Bayern home win with BTTS
            (105, 78, 2023, "2023-02-14T20:00:00Z", "Bayern Munich", "Dortmund",
             "FT", 2, 1, "2023-02-14T22:00:00Z"),
        ]

    for m in matches:
        conn.execute(
            "INSERT INTO fixtures_results VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", m,
        )
    conn.commit()
    return conn


def _default_tracks(ema=0.22):
    return {
        role: AgentTrackRecord(agent_id=role, league_id=78, ema_ev_brier=ema)
        for role in AgentRole
    }


# ---------------------------------------------------------------------------
# H2H stats computation
# ---------------------------------------------------------------------------

class TestH2HStats:

    def test_basic_stats(self):
        """Compute H2H stats from 6 matches."""
        conn = _create_h2h_db()
        agent = HistoricalAgent()
        result = agent.analyze(
            conn, fixture_id=1000, market_id=MarketType.MATCH_WINNER,
        )
        conn.close()

        assert result is not None
        stats = result.metadata["h2h_stats"]

        # From Bayern's perspective:
        # 100: Bayern home win (3-1)
        # 101: Bayern home win (2-0)
        # 102: reversed, Bayern away win (1-2, Bayern scored 2)
        # 103: draw (1-1)
        # 104: reversed, Dortmund home win (3-0, Bayern as away lost)
        # 105: Bayern home win (2-1)
        assert stats["home_wins"] == 4  # 100, 101, 102, 105
        assert stats["away_wins"] == 1  # 104
        assert stats["draws"] == 1      # 103
        assert stats["total"] == 6

    def test_home_win_rate(self):
        conn = _create_h2h_db()
        agent = HistoricalAgent()
        result = agent.analyze(
            conn, fixture_id=1000, market_id=MarketType.MATCH_WINNER,
        )
        conn.close()

        # 4 wins out of 6
        assert result is not None
        assert result.prediction == pytest.approx(4 / 6, abs=1e-6)

    def test_over25_rate(self):
        conn = _create_h2h_db()
        agent = HistoricalAgent()
        result = agent.analyze(
            conn, fixture_id=1000, market_id=MarketType.OVER_UNDER_25,
        )
        conn.close()

        assert result is not None
        # Over 2.5: 100 (4 goals), 101 (2, no), 102 (3), 103 (2, no),
        #           104 (3), 105 (3) → 4 out of 6
        assert result.prediction == pytest.approx(4 / 6, abs=1e-6)

    def test_btts_rate(self):
        conn = _create_h2h_db()
        agent = HistoricalAgent()
        result = agent.analyze(
            conn, fixture_id=1000, market_id=MarketType.BTTS,
        )
        conn.close()

        assert result is not None
        # BTTS: 100 (3-1, yes), 101 (2-0, no), 102 (1-2, yes), 103 (1-1, yes),
        #       104 (3-0, no), 105 (2-1, yes) → 4 out of 6
        assert result.prediction == pytest.approx(4 / 6, abs=1e-6)


# ---------------------------------------------------------------------------
# Reversed fixture handling
# ---------------------------------------------------------------------------

class TestReversedFixtures:

    def test_all_reversed(self):
        """When all H2H matches have reversed home/away, stats still correct."""
        matches = [
            (100, 78, 2024, "2024-01-10T20:00:00Z", "Dortmund", "Bayern Munich",
             "FT", 0, 3, "2024-01-10T22:00:00Z"),  # Bayern away win → home_win
            (101, 78, 2024, "2024-04-15T20:00:00Z", "Dortmund", "Bayern Munich",
             "FT", 2, 1, "2024-04-15T22:00:00Z"),  # Dortmund home win → away_win
            (102, 78, 2024, "2024-08-20T20:00:00Z", "Dortmund", "Bayern Munich",
             "FT", 1, 1, "2024-08-20T22:00:00Z"),  # Draw
        ]
        conn = _create_h2h_db(matches)
        agent = HistoricalAgent()
        result = agent.analyze(
            conn, fixture_id=1000, market_id=MarketType.MATCH_WINNER,
        )
        conn.close()

        assert result is not None
        stats = result.metadata["h2h_stats"]
        assert stats["home_wins"] == 1   # Bayern won as away
        assert stats["away_wins"] == 1   # Dortmund won as home
        assert stats["draws"] == 1


# ---------------------------------------------------------------------------
# Sample-size confidence
# ---------------------------------------------------------------------------

class TestSampleConfidence:

    def test_high_confidence(self):
        assert _sample_confidence(5) == CONFIDENCE_HIGH
        assert _sample_confidence(10) == CONFIDENCE_HIGH
        assert _sample_confidence(20) == CONFIDENCE_HIGH

    def test_medium_confidence(self):
        assert _sample_confidence(3) == CONFIDENCE_MED
        assert _sample_confidence(4) == CONFIDENCE_MED

    def test_low_confidence(self):
        assert _sample_confidence(2) == CONFIDENCE_LOW

    def test_agent_confidence_scales_with_matches(self):
        """Agent with >= 5 H2H matches gets CONFIDENCE_HIGH."""
        conn = _create_h2h_db()  # 6 matches
        agent = HistoricalAgent()
        result = agent.analyze(
            conn, fixture_id=1000, market_id=MarketType.MATCH_WINNER,
        )
        conn.close()

        assert result is not None
        assert result.confidence == CONFIDENCE_HIGH

    def test_agent_confidence_low_with_few_matches(self):
        """Agent with only 2 H2H matches gets CONFIDENCE_LOW."""
        matches = [
            (100, 78, 2024, "2024-01-10T20:00:00Z", "Bayern Munich", "Dortmund",
             "FT", 2, 1, "2024-01-10T22:00:00Z"),
            (101, 78, 2024, "2024-04-15T20:00:00Z", "Dortmund", "Bayern Munich",
             "FT", 0, 1, "2024-04-15T22:00:00Z"),
        ]
        conn = _create_h2h_db(matches)
        agent = HistoricalAgent()
        result = agent.analyze(
            conn, fixture_id=1000, market_id=MarketType.MATCH_WINNER,
        )
        conn.close()

        assert result is not None
        assert result.confidence == CONFIDENCE_LOW


# ---------------------------------------------------------------------------
# Minimum threshold
# ---------------------------------------------------------------------------

class TestMinimumThreshold:

    def test_below_minimum_returns_none(self):
        """Less than MIN_H2H_MATCHES → None."""
        matches = [
            (100, 78, 2024, "2024-01-10T20:00:00Z", "Bayern Munich", "Dortmund",
             "FT", 2, 1, "2024-01-10T22:00:00Z"),
        ]
        conn = _create_h2h_db(matches)
        agent = HistoricalAgent()
        result = agent.analyze(
            conn, fixture_id=1000, market_id=MarketType.MATCH_WINNER,
        )
        conn.close()

        assert result is None

    def test_no_h2h_history_returns_none(self):
        """Teams never played → None."""
        conn = _create_h2h_db(matches=[])
        agent = HistoricalAgent()
        result = agent.analyze(
            conn, fixture_id=1000, market_id=MarketType.MATCH_WINNER,
        )
        conn.close()

        assert result is None

    def test_fixture_not_found_returns_none(self):
        """Non-existent fixture → None."""
        conn = _create_h2h_db()
        agent = HistoricalAgent()
        result = agent.analyze(
            conn, fixture_id=9999, market_id=MarketType.MATCH_WINNER,
        )
        conn.close()

        assert result is None

    def test_at_minimum_returns_analysis(self):
        """Exactly MIN_H2H_MATCHES → valid analysis."""
        matches = [
            (100, 78, 2024, "2024-01-10T20:00:00Z", "Bayern Munich", "Dortmund",
             "FT", 2, 1, "2024-01-10T22:00:00Z"),
            (101, 78, 2024, "2024-04-15T20:00:00Z", "Bayern Munich", "Dortmund",
             "FT", 1, 0, "2024-04-15T22:00:00Z"),
        ]
        conn = _create_h2h_db(matches)
        agent = HistoricalAgent()
        result = agent.analyze(
            conn, fixture_id=1000, market_id=MarketType.MATCH_WINNER,
        )
        conn.close()

        assert result is not None
        assert result.prediction == 1.0  # 2 out of 2 home wins


# ---------------------------------------------------------------------------
# Schema compliance
# ---------------------------------------------------------------------------

class TestSchemaCompliance:

    def test_agent_analysis_valid(self):
        conn = _create_h2h_db()
        agent = HistoricalAgent()
        result = agent.analyze(
            conn, fixture_id=1000, market_id=MarketType.MATCH_WINNER,
        )
        conn.close()

        assert result is not None
        assert isinstance(result, AgentAnalysis)
        assert result.agent_id == AgentRole.HISTORICAL
        assert result.match_id == "fixture_1000"
        assert result.market_id == MarketType.MATCH_WINNER
        assert 0.0 <= result.prediction <= 1.0
        assert 0.0 <= result.confidence <= 1.0

    def test_metadata_includes_h2h_details(self):
        conn = _create_h2h_db()
        agent = HistoricalAgent()
        result = agent.analyze(
            conn, fixture_id=1000, market_id=MarketType.MATCH_WINNER,
        )
        conn.close()

        assert result is not None
        assert "h2h_matches" in result.metadata
        assert "h2h_stats" in result.metadata
        assert "league_id" in result.metadata
        assert result.metadata["h2h_matches"] == 6

    def test_async_wrapper(self):
        """analyze_async delegates to analyze."""
        import asyncio

        conn = _create_h2h_db()
        agent = HistoricalAgent()
        result = asyncio.run(
            agent.analyze_async(
                conn, fixture_id=1000, market_id=MarketType.MATCH_WINNER,
            )
        )
        conn.close()

        assert result is not None
        assert result.agent_id == AgentRole.HISTORICAL


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------

class TestEdgeCases:

    def test_all_draws(self):
        """All H2H matches are draws → prediction = 0.0 for home win."""
        matches = [
            (100, 78, 2024, "2024-01-10T20:00:00Z", "Bayern Munich", "Dortmund",
             "FT", 1, 1, "2024-01-10T22:00:00Z"),
            (101, 78, 2024, "2024-04-15T20:00:00Z", "Bayern Munich", "Dortmund",
             "FT", 0, 0, "2024-04-15T22:00:00Z"),
            (102, 78, 2024, "2024-08-20T20:00:00Z", "Bayern Munich", "Dortmund",
             "FT", 2, 2, "2024-08-20T22:00:00Z"),
        ]
        conn = _create_h2h_db(matches)
        agent = HistoricalAgent()
        result = agent.analyze(
            conn, fixture_id=1000, market_id=MarketType.MATCH_WINNER,
        )
        conn.close()

        assert result is not None
        assert result.prediction == 0.0

    def test_only_non_ft_matches_ignored(self):
        """Non-FT matches should not appear in H2H history."""
        matches = [
            (100, 78, 2024, "2024-01-10T20:00:00Z", "Bayern Munich", "Dortmund",
             "NS", None, None, "2024-01-10T22:00:00Z"),  # Not finished
            (101, 78, 2024, "2024-04-15T20:00:00Z", "Bayern Munich", "Dortmund",
             "FT", 2, 1, "2024-04-15T22:00:00Z"),
        ]
        conn = _create_h2h_db(matches)
        agent = HistoricalAgent()
        result = agent.analyze(
            conn, fixture_id=1000, market_id=MarketType.MATCH_WINNER,
        )
        conn.close()

        # Only 1 FT match, below MIN_H2H_MATCHES
        assert result is None


# ---------------------------------------------------------------------------
# Orchestrator integration
# ---------------------------------------------------------------------------

class TestOrchestratorIntegration:

    def _mock_agent(self, role, prediction=0.55, confidence=0.7):
        agent = MagicMock()
        agent.ROLE = role
        analysis = AgentAnalysis(
            agent_id=role,
            match_id="fixture_100",
            market_id=MarketType.MATCH_WINNER,
            prediction=prediction,
            confidence=confidence,
        )
        agent.analyze_async = AsyncMock(return_value=analysis)
        return agent

    def test_historical_agent_participates_in_consensus(self):
        """HistoricalAgent output included in ConsensusResult."""
        agents = [
            self._mock_agent(AgentRole.FORM, prediction=0.55),
            self._mock_agent(AgentRole.TACTICAL, prediction=0.58),
            self._mock_agent(AgentRole.MARKET, prediction=0.52),
            self._mock_agent(AgentRole.HISTORICAL, prediction=0.65),
        ]
        orch = DebateOrchestrator(agents=agents)

        result = orch.run_debate_sync(
            MagicMock(),
            fixture_id=100,
            market_id=MarketType.MATCH_WINNER,
            decimal_odds=2.2,
            track_records=_default_tracks(),
        )

        assert isinstance(result, ConsensusResult)
        assert len(result.participating_agents) == 4
        assert AgentRole.HISTORICAL in result.participating_agents
        assert "HistoricalAgent" in result.impact_matrix
