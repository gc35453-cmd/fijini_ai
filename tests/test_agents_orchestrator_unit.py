# tests/test_agents_orchestrator_unit.py
"""Unit tests for DebateOrchestrator.

Validates end-to-end flow: FormAgent → Orchestrator → ConsensusEngine,
ensuring valid ConsensusResult or NoBetSignal output without breaking
Pydantic contracts.
"""
import asyncio
import sqlite3
from unittest.mock import AsyncMock, MagicMock, patch

import numpy as np
import pytest

from backend.agents.consensus import MAX_KELLY
from backend.agents.context_agent import ContextAgent
from backend.agents.form_agent import FormAgent
from backend.agents.orchestrator import DebateOrchestrator
from backend.agents.schemas import (
    AgentAnalysis,
    AgentRole,
    AgentTrackRecord,
    ConsensusResult,
    ContextInsight,
    MarketType,
    NoBetSignal,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _mock_agent(
    role: AgentRole = AgentRole.FORM,
    prediction: float = 0.55,
    confidence: float = 0.7,
    returns_none: bool = False,
    raises: bool = False,
) -> FormAgent:
    """Create a mock agent that returns a controlled AgentAnalysis."""
    agent = MagicMock(spec=FormAgent)
    agent.ROLE = role

    if raises:
        agent.analyze_async = AsyncMock(side_effect=RuntimeError("agent crashed"))
    elif returns_none:
        agent.analyze_async = AsyncMock(return_value=None)
    else:
        analysis = AgentAnalysis(
            agent_id=role,
            match_id="fixture_100",
            market_id=MarketType.MATCH_WINNER,
            prediction=prediction,
            confidence=confidence,
        )
        agent.analyze_async = AsyncMock(return_value=analysis)

    return agent


def _default_tracks(ema: float = 0.22) -> dict:
    return {
        role: AgentTrackRecord(agent_id=role, league_id=78, ema_ev_brier=ema)
        for role in AgentRole
    }


# ---------------------------------------------------------------------------
# Basic orchestration
# ---------------------------------------------------------------------------

class TestOrchestratorBasic:

    def test_single_agent_returns_consensus(self):
        """One agent with positive edge ⟹ ConsensusResult."""
        agent = _mock_agent(prediction=0.60, confidence=0.8)
        orch = DebateOrchestrator(agents=[agent])

        result = orch.run_debate_sync(
            MagicMock(),
            fixture_id=100,
            market_id=MarketType.MATCH_WINNER,
            decimal_odds=2.5,
            track_records=_default_tracks(),
        )

        assert isinstance(result, ConsensusResult)
        assert result.match_id == "fixture_100"
        assert result.market_id == MarketType.MATCH_WINNER
        assert result.consensus_probability == 0.60
        assert result.kelly_fraction <= MAX_KELLY

    def test_multiple_agents_returns_consensus(self):
        """Multiple agreeing agents ⟹ ConsensusResult."""
        agents = [
            _mock_agent(AgentRole.FORM, prediction=0.58, confidence=0.8),
            _mock_agent(AgentRole.TACTICAL, prediction=0.55, confidence=0.7),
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
        assert len(result.participating_agents) == 2
        assert AgentRole.FORM in result.participating_agents
        assert AgentRole.TACTICAL in result.participating_agents

    def test_negative_edge_no_bet(self):
        """Low prediction with low odds ⟹ is_bet_recommended=False."""
        agent = _mock_agent(prediction=0.30, confidence=0.9)
        orch = DebateOrchestrator(agents=[agent])

        result = orch.run_debate_sync(
            MagicMock(),
            fixture_id=100,
            market_id=MarketType.MATCH_WINNER,
            decimal_odds=2.0,
            track_records=_default_tracks(),
        )

        assert isinstance(result, ConsensusResult)
        assert result.is_bet_recommended is False
        assert result.kelly_fraction == 0.0


# ---------------------------------------------------------------------------
# Abort conditions
# ---------------------------------------------------------------------------

class TestOrchestratorAbort:

    def test_all_agents_fail_returns_no_bet(self):
        """All agents returning None ⟹ NoBetSignal."""
        agents = [
            _mock_agent(returns_none=True),
            _mock_agent(role=AgentRole.TACTICAL, returns_none=True),
        ]
        orch = DebateOrchestrator(agents=agents)

        result = orch.run_debate_sync(
            MagicMock(),
            fixture_id=100,
            market_id=MarketType.MATCH_WINNER,
            decimal_odds=2.0,
            track_records=_default_tracks(),
        )

        assert isinstance(result, NoBetSignal)
        assert "No agent" in result.reason

    def test_agent_exception_gracefully_handled(self):
        """An agent that raises should not crash the orchestrator."""
        agents = [
            _mock_agent(AgentRole.FORM, prediction=0.55),
            _mock_agent(AgentRole.TACTICAL, raises=True),
        ]
        orch = DebateOrchestrator(agents=agents)

        result = orch.run_debate_sync(
            MagicMock(),
            fixture_id=100,
            market_id=MarketType.MATCH_WINNER,
            decimal_odds=2.5,
            track_records=_default_tracks(),
        )

        # FORM succeeds, TACTICAL crashed — should still get a result
        assert isinstance(result, ConsensusResult)
        assert len(result.participating_agents) == 1

    def test_zero_track_scores_abort(self):
        """All agents with ema_ev_brier=0 ⟹ NoBetSignal from ConsensusEngine."""
        agent = _mock_agent(prediction=0.60)
        orch = DebateOrchestrator(agents=[agent])

        result = orch.run_debate_sync(
            MagicMock(),
            fixture_id=100,
            market_id=MarketType.MATCH_WINNER,
            decimal_odds=2.5,
            track_records=_default_tracks(ema=0.0),
        )

        assert isinstance(result, NoBetSignal)
        assert "track score" in result.reason.lower()


# ---------------------------------------------------------------------------
# Impact matrix and traceability
# ---------------------------------------------------------------------------

class TestOrchestratorTraceability:

    def test_impact_matrix_present(self):
        """ConsensusResult must include impact_matrix with agent keys."""
        agents = [
            _mock_agent(AgentRole.FORM, prediction=0.55),
            _mock_agent(AgentRole.MARKET, prediction=0.60),
        ]
        orch = DebateOrchestrator(agents=agents)

        result = orch.run_debate_sync(
            MagicMock(),
            fixture_id=100,
            market_id=MarketType.MATCH_WINNER,
            decimal_odds=2.5,
            track_records=_default_tracks(),
        )

        assert isinstance(result, ConsensusResult)
        assert "FormAgent" in result.impact_matrix
        assert "MarketAgent" in result.impact_matrix

    def test_default_track_records_used(self):
        """When no track_records provided, defaults are used (ema=0.22)."""
        agent = _mock_agent(prediction=0.60)
        orch = DebateOrchestrator(agents=[agent])

        result = orch.run_debate_sync(
            MagicMock(),
            fixture_id=100,
            market_id=MarketType.MATCH_WINNER,
            decimal_odds=2.5,
            # No track_records — uses defaults
        )

        assert isinstance(result, ConsensusResult)
        assert result.consensus_probability == 0.60


# ---------------------------------------------------------------------------
# Market types
# ---------------------------------------------------------------------------

class TestOrchestratorMarkets:

    def test_over_under_market(self):
        agent = _mock_agent(prediction=0.65, confidence=0.8)
        # Override the analysis to use OVER_UNDER_25
        analysis = AgentAnalysis(
            agent_id=AgentRole.FORM,
            match_id="fixture_100",
            market_id=MarketType.OVER_UNDER_25,
            prediction=0.65,
            confidence=0.8,
        )
        agent.analyze_async = AsyncMock(return_value=analysis)
        orch = DebateOrchestrator(agents=[agent])

        result = orch.run_debate_sync(
            MagicMock(),
            fixture_id=100,
            market_id=MarketType.OVER_UNDER_25,
            decimal_odds=1.90,
            track_records=_default_tracks(),
        )

        assert isinstance(result, ConsensusResult)
        assert result.market_id == MarketType.OVER_UNDER_25

    def test_btts_market(self):
        analysis = AgentAnalysis(
            agent_id=AgentRole.FORM,
            match_id="fixture_100",
            market_id=MarketType.BTTS,
            prediction=0.55,
            confidence=0.7,
        )
        agent = _mock_agent()
        agent.analyze_async = AsyncMock(return_value=analysis)
        orch = DebateOrchestrator(agents=[agent])

        result = orch.run_debate_sync(
            MagicMock(),
            fixture_id=100,
            market_id=MarketType.BTTS,
            decimal_odds=2.10,
            track_records=_default_tracks(),
        )

        assert isinstance(result, ConsensusResult)
        assert result.market_id == MarketType.BTTS


# ---------------------------------------------------------------------------
# End-to-end Pydantic contract validation
# ---------------------------------------------------------------------------

class TestOrchestratorContracts:

    def test_consensus_result_passes_pydantic_validation(self):
        """The ConsensusResult produced by the full pipeline must be valid Pydantic."""
        agent = _mock_agent(prediction=0.58, confidence=0.85)
        orch = DebateOrchestrator(agents=[agent])

        result = orch.run_debate_sync(
            MagicMock(),
            fixture_id=100,
            market_id=MarketType.MATCH_WINNER,
            decimal_odds=2.3,
            track_records=_default_tracks(),
        )

        assert isinstance(result, ConsensusResult)
        # Re-validate by reconstructing from dict — will raise if invalid
        validated = ConsensusResult.model_validate(result.model_dump())
        assert validated.match_id == result.match_id
        assert validated.kelly_fraction == result.kelly_fraction

    def test_no_bet_signal_passes_pydantic_validation(self):
        """NoBetSignal must also be valid Pydantic."""
        agents = [_mock_agent(returns_none=True)]
        orch = DebateOrchestrator(agents=agents)

        result = orch.run_debate_sync(
            MagicMock(),
            fixture_id=100,
            market_id=MarketType.MATCH_WINNER,
            decimal_odds=2.0,
        )

        assert isinstance(result, NoBetSignal)
        validated = NoBetSignal.model_validate(result.model_dump())
        assert validated.reason == result.reason


# ---------------------------------------------------------------------------
# Helpers for skip_context and prediction logging tests
# ---------------------------------------------------------------------------

def _in_memory_conn() -> sqlite3.Connection:
    """Create an in-memory SQLite DB with fixtures_results (needed by _resolve_kickoff)."""
    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE fixtures_results ("
        "fixture_id INTEGER PRIMARY KEY, home_team TEXT, away_team TEXT, "
        "league_id INTEGER, kickoff_utc TEXT, status TEXT, "
        "goals_home INTEGER, goals_away INTEGER)"
    )
    return conn


def _mock_context_agent(adjustment=0.05, confidence=0.8):
    """Create a mock ContextAgent that returns a controlled ContextInsight."""
    insight = ContextInsight(
        match_id="fixture_100",
        rationale="Key opposition player confirmed injured for the match",
        probability_adjustment=adjustment,
        confidence=confidence,
        tools_used=["google_search"],
        sources=["https://example.com/news"],
    )
    mock = MagicMock(spec=ContextAgent)
    mock.analyze_async = AsyncMock(return_value=insight)
    return mock, insight


# ---------------------------------------------------------------------------
# skip_context flag
# ---------------------------------------------------------------------------

class TestOrchestratorSkipContext:

    def test_skip_context_blocks_context_agent(self):
        """skip_context=True prevents ContextAgent call even when escalation triggers."""
        # anomaly=True → escalation triggers
        agent = _mock_agent(AgentRole.FORM, prediction=0.65, confidence=0.8)
        agent.analyze_async = AsyncMock(return_value=AgentAnalysis(
            agent_id=AgentRole.FORM,
            match_id="fixture_100",
            market_id=MarketType.MATCH_WINNER,
            prediction=0.65,
            confidence=0.8,
            anomaly_flag=True,
            anomaly_context="xG divergence",
        ))
        ctx_agent, _ = _mock_context_agent()

        orch = DebateOrchestrator(agents=[agent], context_agent=ctx_agent)
        result = orch.run_debate_sync(
            _in_memory_conn(),
            fixture_id=100,
            market_id=MarketType.MATCH_WINNER,
            decimal_odds=2.5,
            track_records=_default_tracks(),
            skip_context=True,
        )

        ctx_agent.analyze_async.assert_not_called()
        assert isinstance(result, ConsensusResult)
        assert result.context_insight is None

    def test_skip_context_false_allows_context_agent(self):
        """skip_context=False (default) still invokes ContextAgent on escalation."""
        agent = _mock_agent(AgentRole.FORM, prediction=0.65, confidence=0.8)
        agent.analyze_async = AsyncMock(return_value=AgentAnalysis(
            agent_id=AgentRole.FORM,
            match_id="fixture_100",
            market_id=MarketType.MATCH_WINNER,
            prediction=0.65,
            confidence=0.8,
            anomaly_flag=True,
            anomaly_context="xG divergence",
        ))
        ctx_agent, _ = _mock_context_agent()

        orch = DebateOrchestrator(agents=[agent], context_agent=ctx_agent)
        result = orch.run_debate_sync(
            _in_memory_conn(),
            fixture_id=100,
            market_id=MarketType.MATCH_WINNER,
            decimal_odds=2.5,
            track_records=_default_tracks(),
            skip_context=False,
        )

        ctx_agent.analyze_async.assert_called_once()
        assert isinstance(result, ConsensusResult)
        assert result.escalated is True
        assert result.context_insight is not None

    def test_skip_context_preserves_original_predictions(self):
        """With skip_context=True, consensus uses unadjusted predictions."""
        agent = _mock_agent(AgentRole.FORM, prediction=0.60, confidence=0.8)
        agent.analyze_async = AsyncMock(return_value=AgentAnalysis(
            agent_id=AgentRole.FORM,
            match_id="fixture_100",
            market_id=MarketType.MATCH_WINNER,
            prediction=0.60,
            confidence=0.8,
            anomaly_flag=True,
            anomaly_context="xG divergence",
        ))
        # Large adjustment that would change consensus significantly
        ctx_agent, _ = _mock_context_agent(adjustment=0.30, confidence=1.0)

        orch = DebateOrchestrator(agents=[agent], context_agent=ctx_agent)
        result = orch.run_debate_sync(
            _in_memory_conn(),
            fixture_id=100,
            market_id=MarketType.MATCH_WINNER,
            decimal_odds=2.5,
            track_records=_default_tracks(),
            skip_context=True,
        )

        assert isinstance(result, ConsensusResult)
        # No context adjustment → consensus = raw prediction
        assert result.consensus_probability == pytest.approx(0.60, abs=1e-4)

    def test_skip_context_with_market_shock(self):
        """Even market_shock=True can't override skip_context=True."""
        agent = _mock_agent(AgentRole.FORM, prediction=0.55, confidence=0.7)
        ctx_agent, _ = _mock_context_agent()

        orch = DebateOrchestrator(agents=[agent], context_agent=ctx_agent)
        result = orch.run_debate_sync(
            _in_memory_conn(),
            fixture_id=100,
            market_id=MarketType.MATCH_WINNER,
            decimal_odds=2.5,
            track_records=_default_tracks(),
            market_shock=True,
            skip_context=True,
        )

        ctx_agent.analyze_async.assert_not_called()
        assert isinstance(result, ConsensusResult)
        assert result.context_insight is None


# ---------------------------------------------------------------------------
# Prediction logging
# ---------------------------------------------------------------------------

class TestOrchestratorPredictionLogging:

    def test_predictions_logged_after_round_1a(self):
        """Agent predictions are persisted in agent_predictions_log."""
        conn = _in_memory_conn()
        agents = [
            _mock_agent(AgentRole.FORM, prediction=0.58, confidence=0.8),
            _mock_agent(AgentRole.TACTICAL, prediction=0.55, confidence=0.7),
        ]
        orch = DebateOrchestrator(agents=agents)

        orch.run_debate_sync(
            conn,
            fixture_id=100,
            market_id=MarketType.MATCH_WINNER,
            decimal_odds=2.2,
            track_records=_default_tracks(),
        )

        rows = conn.execute(
            "SELECT fixture_id, market_id, agent_id, prediction, confidence "
            "FROM agent_predictions_log ORDER BY agent_id"
        ).fetchall()

        assert len(rows) == 2
        form_row = [r for r in rows if r[2] == "FormAgent"][0]
        tact_row = [r for r in rows if r[2] == "TacticalAgent"][0]
        assert form_row[0] == 100  # fixture_id
        assert form_row[1] == 1    # market_id (MATCH_WINNER)
        assert form_row[3] == pytest.approx(0.58)
        assert form_row[4] == pytest.approx(0.8)
        assert tact_row[3] == pytest.approx(0.55)
        conn.close()

    def test_predictions_upsert_on_rerun(self):
        """Re-running debate for same fixture updates rows, doesn't duplicate."""
        conn = _in_memory_conn()
        agent = _mock_agent(AgentRole.FORM, prediction=0.55, confidence=0.7)
        orch = DebateOrchestrator(agents=[agent])

        orch.run_debate_sync(
            conn,
            fixture_id=100,
            market_id=MarketType.MATCH_WINNER,
            decimal_odds=2.2,
            track_records=_default_tracks(),
        )

        # Change prediction and re-run
        agent.analyze_async = AsyncMock(return_value=AgentAnalysis(
            agent_id=AgentRole.FORM,
            match_id="fixture_100",
            market_id=MarketType.MATCH_WINNER,
            prediction=0.62,
            confidence=0.85,
        ))
        orch.run_debate_sync(
            conn,
            fixture_id=100,
            market_id=MarketType.MATCH_WINNER,
            decimal_odds=2.2,
            track_records=_default_tracks(),
        )

        rows = conn.execute(
            "SELECT prediction, confidence FROM agent_predictions_log"
        ).fetchall()
        assert len(rows) == 1  # upsert, not duplicate
        assert rows[0][0] == pytest.approx(0.62)
        assert rows[0][1] == pytest.approx(0.85)
        conn.close()

    def test_no_predictions_logged_when_all_agents_fail(self):
        """When all agents fail, no rows are logged (no analyses to log)."""
        conn = _in_memory_conn()
        agents = [_mock_agent(returns_none=True)]
        orch = DebateOrchestrator(agents=agents)

        orch.run_debate_sync(
            conn,
            fixture_id=100,
            market_id=MarketType.MATCH_WINNER,
            decimal_odds=2.0,
            track_records=_default_tracks(),
        )

        # Table may or may not exist — either way, 0 rows
        try:
            count = conn.execute(
                "SELECT COUNT(*) FROM agent_predictions_log"
            ).fetchone()[0]
        except sqlite3.OperationalError:
            count = 0  # table doesn't exist because logging was never called
        assert count == 0
        conn.close()

    def test_prediction_logging_failure_does_not_crash(self):
        """If logging fails (e.g., read-only conn), the debate still completes."""
        mock_conn = MagicMock()
        # Make execute raise on the CREATE TABLE call
        mock_conn.execute.side_effect = sqlite3.OperationalError("read-only")

        agent = _mock_agent(prediction=0.60, confidence=0.8)
        orch = DebateOrchestrator(agents=[agent])

        # skip_context=True to avoid ContextAgent also hitting the broken conn
        result = orch.run_debate_sync(
            mock_conn,
            fixture_id=100,
            market_id=MarketType.MATCH_WINNER,
            decimal_odds=2.5,
            track_records=_default_tracks(),
            skip_context=True,
        )
