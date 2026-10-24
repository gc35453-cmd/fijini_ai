# tests/test_agents_context_unit.py
"""Unit tests for ContextAgent (Gemini 1.5 Pro integration).

All Gemini API calls are mocked — no real API key or network required.
Tests validate:
- ContextInsight schema compliance
- Probability adjustment clamping and application
- System prompt construction
- Graceful handling of API failures
- Orchestrator Round 2 integration with adjustment applied to consensus
"""
import asyncio
import json
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from backend.agents.context_agent import (
    ContextAgent,
    _build_system_prompt,
    _clamp,
    _resolve_fixture_metadata,
)
from backend.agents.orchestrator import _apply_context_adjustment
from backend.agents.consensus import build_consensus
from backend.agents.orchestrator import DebateOrchestrator
from backend.agents.schemas import (
    AgentAnalysis,
    AgentRole,
    AgentTrackRecord,
    ConsensusResult,
    ContextInsight,
    EscalationDecision,
    EscalationReason,
    MarketType,
    NoBetSignal,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

def _make_analyses(
    predictions=(0.55, 0.60),
    anomaly_flags=(False, True),
) -> list:
    """Create a list of AgentAnalysis for testing."""
    roles = [AgentRole.FORM, AgentRole.TACTICAL, AgentRole.MARKET]
    analyses = []
    for i, (pred, flag) in enumerate(zip(predictions, anomaly_flags)):
        role = roles[i % len(roles)]
        analyses.append(
            AgentAnalysis(
                agent_id=role,
                match_id="fixture_100",
                market_id=MarketType.MATCH_WINNER,
                prediction=pred,
                confidence=0.7,
                anomaly_flag=flag,
                anomaly_context="xG divergence" if flag else None,
            )
        )
    return analyses


def _make_escalation(
    should_escalate=True,
    reasons=None,
    pre_p=0.575,
    edge=0.21,
) -> EscalationDecision:
    if reasons is None:
        reasons = [EscalationReason.HIGH_EDGE]
    return EscalationDecision(
        should_escalate=should_escalate,
        reasons=reasons if should_escalate else [],
        pre_consensus_probability=pre_p,
        interim_edge=edge,
    )


def _gemini_response(
    adjustment=0.05,
    rationale="Key striker injured, favors the home side significantly",
    confidence=0.8,
    tools_used=None,
    sources=None,
):
    """Create a mock Gemini JSON response."""
    return {
        "probability_adjustment": adjustment,
        "rationale": rationale,
        "confidence": confidence,
        "tools_used": tools_used or ["google_search"],
        "sources": sources or ["https://example.com/injury-report"],
    }


def _default_tracks(ema=0.22):
    return {
        role: AgentTrackRecord(agent_id=role, league_id=78, ema_ev_brier=ema)
        for role in AgentRole
    }


# ---------------------------------------------------------------------------
# ContextInsight schema tests
# ---------------------------------------------------------------------------

class TestContextInsightSchema:

    def test_valid_positive_adjustment(self):
        insight = ContextInsight(
            match_id="fixture_100",
            rationale="Key player suspended from away team",
            probability_adjustment=0.10,
            confidence=0.8,
        )
        assert insight.probability_adjustment == 0.10
        assert insight.confidence == 0.8

    def test_valid_negative_adjustment(self):
        insight = ContextInsight(
            match_id="fixture_100",
            rationale="Home team's star striker out with injury",
            probability_adjustment=-0.15,
            confidence=0.9,
        )
        assert insight.probability_adjustment == -0.15

    def test_zero_adjustment(self):
        insight = ContextInsight(
            match_id="fixture_100",
            rationale="No significant contextual factors found for this match",
            probability_adjustment=0.0,
            confidence=0.5,
        )
        assert insight.probability_adjustment == 0.0

    def test_max_positive_adjustment(self):
        insight = ContextInsight(
            match_id="fixture_100",
            rationale="Multiple key players out — extreme situation",
            probability_adjustment=0.5,
            confidence=1.0,
        )
        assert insight.probability_adjustment == 0.5

    def test_max_negative_adjustment(self):
        insight = ContextInsight(
            match_id="fixture_100",
            rationale="Entire starting XI unavailable due to illness",
            probability_adjustment=-0.5,
            confidence=1.0,
        )
        assert insight.probability_adjustment == -0.5

    def test_adjustment_out_of_range_rejected(self):
        with pytest.raises(Exception):
            ContextInsight(
                match_id="fixture_100",
                rationale="This should not be valid with excessive adjustment",
                probability_adjustment=0.6,
                confidence=0.5,
            )

    def test_rationale_too_short_rejected(self):
        with pytest.raises(Exception):
            ContextInsight(
                match_id="fixture_100",
                rationale="short",
                probability_adjustment=0.0,
                confidence=0.5,
            )

    def test_confidence_out_of_range_rejected(self):
        with pytest.raises(Exception):
            ContextInsight(
                match_id="fixture_100",
                rationale="Valid rationale text here",
                probability_adjustment=0.0,
                confidence=1.5,
            )

    def test_tools_and_sources_default_empty(self):
        insight = ContextInsight(
            match_id="fixture_100",
            rationale="No tools used in this analysis for the match",
            probability_adjustment=0.0,
            confidence=0.5,
        )
        assert insight.tools_used == []
        assert insight.sources == []

    def test_tools_and_sources_populated(self):
        insight = ContextInsight(
            match_id="fixture_100",
            rationale="Found injury report via Google Search grounding",
            probability_adjustment=0.08,
            confidence=0.7,
            tools_used=["google_search"],
            sources=["https://example.com/news"],
        )
        assert "google_search" in insight.tools_used
        assert len(insight.sources) == 1


# ---------------------------------------------------------------------------
# System prompt construction
# ---------------------------------------------------------------------------

_TEST_MATCH_CONTEXT = "TeamA vs TeamB, Bundesliga, 2026-03-14T15:30:00Z"


class TestSystemPrompt:

    def test_prompt_includes_agent_predictions(self):
        analyses = _make_analyses()
        escalation = _make_escalation()
        prompt = _build_system_prompt(analyses, escalation, _TEST_MATCH_CONTEXT)

        assert "FormAgent" in prompt
        assert "TacticalAgent" in prompt
        assert "0.55" in prompt or "0.5500" in prompt
        assert "0.60" in prompt or "0.6000" in prompt

    def test_prompt_includes_anomaly_context(self):
        analyses = _make_analyses(anomaly_flags=(False, True))
        escalation = _make_escalation(reasons=[EscalationReason.ANOMALY_FLAG])
        prompt = _build_system_prompt(analyses, escalation, _TEST_MATCH_CONTEXT)

        assert "ANOMALY" in prompt
        assert "xG divergence" in prompt

    def test_prompt_includes_escalation_reasons(self):
        escalation = _make_escalation(
            reasons=[EscalationReason.HIGH_EDGE, EscalationReason.ANOMALY_FLAG],
        )
        prompt = _build_system_prompt(_make_analyses(), escalation, _TEST_MATCH_CONTEXT)

        assert "edge_above_threshold" in prompt
        assert "anomaly_detected" in prompt

    def test_prompt_includes_pre_consensus_probability(self):
        escalation = _make_escalation(pre_p=0.62)
        prompt = _build_system_prompt(_make_analyses(), escalation, _TEST_MATCH_CONTEXT)

        assert "0.62" in prompt or "0.6200" in prompt

    def test_prompt_includes_match_context(self):
        prompt = _build_system_prompt(
            _make_analyses(), _make_escalation(), _TEST_MATCH_CONTEXT,
        )
        assert "TeamA vs TeamB" in prompt
        assert "Bundesliga" in prompt


# ---------------------------------------------------------------------------
# Clamp helper
# ---------------------------------------------------------------------------

class TestClamp:

    def test_within_range(self):
        assert _clamp(0.3, -0.5, 0.5) == 0.3

    def test_below_min(self):
        assert _clamp(-0.8, -0.5, 0.5) == -0.5

    def test_above_max(self):
        assert _clamp(0.9, -0.5, 0.5) == 0.5

    def test_at_boundary(self):
        assert _clamp(0.5, -0.5, 0.5) == 0.5
        assert _clamp(-0.5, -0.5, 0.5) == -0.5


# ---------------------------------------------------------------------------
# ContextAgent with mocked Gemini
# ---------------------------------------------------------------------------

class TestContextAgentMocked:

    def _make_agent_with_mock(self, gemini_response):
        """Create a ContextAgent with a fully mocked Gemini client."""
        mock_client = MagicMock()

        # Mock the response object
        mock_response = MagicMock()
        mock_response.text = json.dumps(gemini_response)
        mock_client.models.generate_content.return_value = mock_response

        return ContextAgent(client=mock_client), mock_client

    def _mock_conn(self):
        """Create a mock conn that returns fixture metadata."""
        conn = MagicMock()
        mock_row = {"home_team": "TeamA", "away_team": "TeamB", "league_id": 78, "kickoff_utc": "2026-03-14T15:30:00Z"}
        conn.execute.return_value.fetchone.return_value = mock_row
        return conn

    def test_successful_analysis(self):
        response = _gemini_response(adjustment=0.08, confidence=0.85)
        agent, client = self._make_agent_with_mock(response)

        insight = agent.analyze(
            self._mock_conn(),
            analyses=_make_analyses(),
            escalation=_make_escalation(),
            fixture_id=100,
            match_id="fixture_100",
        )

        assert insight is not None
        assert isinstance(insight, ContextInsight)
        assert insight.probability_adjustment == 0.08
        assert insight.confidence == 0.85
        assert insight.match_id == "fixture_100"
        assert "google_search" in insight.tools_used

    def test_negative_adjustment(self):
        response = _gemini_response(adjustment=-0.12, confidence=0.9)
        agent, _ = self._make_agent_with_mock(response)

        insight = agent.analyze(
            self._mock_conn(),
            analyses=_make_analyses(),
            escalation=_make_escalation(),
            fixture_id=200,
            match_id="fixture_200",
        )

        assert insight is not None
        assert insight.probability_adjustment == -0.12

    def test_zero_adjustment_no_context(self):
        response = _gemini_response(
            adjustment=0.0,
            rationale="No significant contextual factors found for this match",
            confidence=0.5,
        )
        agent, _ = self._make_agent_with_mock(response)

        insight = agent.analyze(
            self._mock_conn(),
            analyses=_make_analyses(),
            escalation=_make_escalation(),
            fixture_id=300,
            match_id="fixture_300",
        )

        assert insight is not None
        assert insight.probability_adjustment == 0.0

    def test_adjustment_clamped_to_max(self):
        response = _gemini_response(adjustment=0.8)  # exceeds 0.5
        agent, _ = self._make_agent_with_mock(response)

        insight = agent.analyze(
            self._mock_conn(),
            analyses=_make_analyses(),
            escalation=_make_escalation(),
            fixture_id=100,
            match_id="fixture_100",
        )

        assert insight is not None
        assert insight.probability_adjustment == 0.5

    def test_adjustment_clamped_to_min(self):
        response = _gemini_response(adjustment=-0.7)  # below -0.5
        agent, _ = self._make_agent_with_mock(response)

        insight = agent.analyze(
            self._mock_conn(),
            analyses=_make_analyses(),
            escalation=_make_escalation(),
            fixture_id=100,
            match_id="fixture_100",
        )

        assert insight is not None
        assert insight.probability_adjustment == -0.5

    def test_confidence_clamped(self):
        response = _gemini_response(confidence=1.5)  # exceeds 1.0
        agent, _ = self._make_agent_with_mock(response)

        insight = agent.analyze(
            self._mock_conn(),
            analyses=_make_analyses(),
            escalation=_make_escalation(),
            fixture_id=100,
            match_id="fixture_100",
        )

        assert insight is not None
        assert insight.confidence == 1.0

    def test_short_rationale_padded(self):
        response = _gemini_response(rationale="ok")
        agent, _ = self._make_agent_with_mock(response)

        insight = agent.analyze(
            self._mock_conn(),
            analyses=_make_analyses(),
            escalation=_make_escalation(),
            fixture_id=100,
            match_id="fixture_100",
        )

        assert insight is not None
        assert len(insight.rationale) >= 10

    def test_gemini_call_failure_returns_none(self):
        mock_client = MagicMock()
        mock_client.models.generate_content.side_effect = RuntimeError("API error")
        agent = ContextAgent(client=mock_client)

        insight = agent.analyze(
            self._mock_conn(),
            analyses=_make_analyses(),
            escalation=_make_escalation(),
            fixture_id=100,
            match_id="fixture_100",
        )

        assert insight is None

    def test_no_client_returns_none(self):
        """ContextAgent without GEMINI_API_KEY returns None."""
        agent = ContextAgent(client=None)
        # Force _client_initialized on the underlying GeminiContextProvider
        # so it doesn't try to create one via GEMINI_API_KEY
        agent._provider._client_initialized = True

        insight = agent.analyze(
            self._mock_conn(),
            analyses=_make_analyses(),
            escalation=_make_escalation(),
            fixture_id=100,
            match_id="fixture_100",
        )

        assert insight is None

    def test_gemini_called_with_google_search_tool(self):
        """Verify that step 1 (research) includes Google Search Grounding."""
        response = _gemini_response()
        agent, client = self._make_agent_with_mock(response)

        agent.analyze(
            self._mock_conn(),
            analyses=_make_analyses(),
            escalation=_make_escalation(),
            fixture_id=100,
            match_id="fixture_100",
        )

        # Two calls: step 1 (research with search), step 2 (structured JSON).
        assert client.models.generate_content.call_count == 2
        step1_kwargs = client.models.generate_content.call_args_list[0]
        config = step1_kwargs.kwargs.get("config") or step1_kwargs[1].get("config")
        assert config is not None
        assert config.tools is not None
        assert len(config.tools) >= 1
        assert config.tools[0].google_search is not None

    def test_gemini_uses_json_response_mime_type(self):
        """Verify step 2 (structured) uses JSON response_mime_type."""
        response = _gemini_response()
        agent, client = self._make_agent_with_mock(response)

        agent.analyze(
            self._mock_conn(),
            analyses=_make_analyses(),
            escalation=_make_escalation(),
            fixture_id=100,
            match_id="fixture_100",
        )

        # Step 2 is the last call.
        step2_kwargs = client.models.generate_content.call_args_list[1]
        config = step2_kwargs.kwargs.get("config") or step2_kwargs[1].get("config")
        assert config.response_mime_type == "application/json"
        # Step 2 must NOT have tools (mutually exclusive with JSON mode).
        assert config.tools is None

    def test_gemini_search_prompt_uses_team_names(self):
        """Step 1 prompt should contain team names, not internal fixture ID."""
        response = _gemini_response()
        agent, client = self._make_agent_with_mock(response)

        agent.analyze(
            self._mock_conn(),
            analyses=_make_analyses(),
            escalation=_make_escalation(),
            fixture_id=100,
            match_id="fixture_100",
        )

        step1_call = client.models.generate_content.call_args_list[0]
        contents = step1_call.kwargs.get("contents", "")
        assert "TeamA vs TeamB" in contents
        assert "fixture_100" not in contents

    def test_async_wrapper(self):
        """analyze_async delegates to analyze."""
        response = _gemini_response(adjustment=0.05)
        agent, _ = self._make_agent_with_mock(response)

        insight = asyncio.run(
            agent.analyze_async(
                self._mock_conn(),
                analyses=_make_analyses(),
                escalation=_make_escalation(),
                fixture_id=100,
                match_id="fixture_100",
            )
        )

        assert insight is not None
        assert insight.probability_adjustment == 0.05


# ---------------------------------------------------------------------------
# Context adjustment application
# ---------------------------------------------------------------------------

class TestApplyContextAdjustment:

    def test_positive_adjustment_clipped_to_cap(self):
        """adj=0.10*1.0=0.10 → clipped to 0.05."""
        analyses = _make_analyses(predictions=(0.50, 0.60), anomaly_flags=(False, False))
        insight = ContextInsight(
            match_id="fixture_100",
            rationale="Key opposition player injured, favoring home team",
            probability_adjustment=0.10,
            confidence=1.0,
        )

        adjusted = _apply_context_adjustment(analyses, insight)

        assert len(adjusted) == 2
        assert adjusted[0].prediction == pytest.approx(0.55, abs=1e-6)
        assert adjusted[1].prediction == pytest.approx(0.65, abs=1e-6)

    def test_negative_adjustment_clipped_to_cap(self):
        """adj=-0.10*1.0=-0.10 → clipped to -0.05."""
        analyses = _make_analyses(predictions=(0.60, 0.70), anomaly_flags=(False, False))
        insight = ContextInsight(
            match_id="fixture_100",
            rationale="Home team star striker ruled out for this match",
            probability_adjustment=-0.10,
            confidence=1.0,
        )

        adjusted = _apply_context_adjustment(analyses, insight)

        assert adjusted[0].prediction == pytest.approx(0.55, abs=1e-6)
        assert adjusted[1].prediction == pytest.approx(0.65, abs=1e-6)

    def test_large_adjustment_clipped(self):
        """adj=0.20*0.5=0.10 → clipped to 0.05."""
        analyses = _make_analyses(predictions=(0.50,), anomaly_flags=(False,))
        insight = ContextInsight(
            match_id="fixture_100",
            rationale="Moderate evidence of weather impact on the match",
            probability_adjustment=0.20,
            confidence=0.5,
        )

        adjusted = _apply_context_adjustment(analyses, insight)

        assert adjusted[0].prediction == pytest.approx(0.55, abs=1e-6)

    def test_adjustment_within_cap_not_clipped(self):
        """adj=0.03*1.0=0.03 < 0.05 → no clip."""
        analyses = _make_analyses(predictions=(0.50,), anomaly_flags=(False,))
        insight = ContextInsight(
            match_id="fixture_100",
            rationale="Minor weather concern, slight advantage to home team",
            probability_adjustment=0.03,
            confidence=1.0,
        )

        adjusted = _apply_context_adjustment(analyses, insight)

        assert adjusted[0].prediction == pytest.approx(0.53, abs=1e-6)
        assert adjusted[0].metadata["context_adjustment_clipped"] is False

    def test_adjustment_clamped_to_0(self):
        """Even after clip to -0.05, prediction can't go below 0."""
        analyses = _make_analyses(predictions=(0.02,), anomaly_flags=(False,))
        insight = ContextInsight(
            match_id="fixture_100",
            rationale="Very negative context detected for this fixture",
            probability_adjustment=-0.20,
            confidence=1.0,
        )

        adjusted = _apply_context_adjustment(analyses, insight)

        assert adjusted[0].prediction == 0.0

    def test_adjustment_clamped_to_1(self):
        """Even after clip to +0.05, prediction can't exceed 1."""
        analyses = _make_analyses(predictions=(0.98,), anomaly_flags=(False,))
        insight = ContextInsight(
            match_id="fixture_100",
            rationale="Extreme positive context for the home side",
            probability_adjustment=0.20,
            confidence=1.0,
        )

        adjusted = _apply_context_adjustment(analyses, insight)

        assert adjusted[0].prediction == 1.0

    def test_zero_adjustment_preserves_predictions(self):
        analyses = _make_analyses(predictions=(0.55,), anomaly_flags=(False,))
        insight = ContextInsight(
            match_id="fixture_100",
            rationale="No significant contextual factors found for this match",
            probability_adjustment=0.0,
            confidence=0.8,
        )

        adjusted = _apply_context_adjustment(analyses, insight)

        assert adjusted[0].prediction == pytest.approx(0.55, abs=1e-6)

    def test_metadata_includes_context_adjustment(self):
        """adj=0.05*0.6=0.03 → within cap, not clipped."""
        analyses = _make_analyses(predictions=(0.50,), anomaly_flags=(False,))
        insight = ContextInsight(
            match_id="fixture_100",
            rationale="Minor weather concerns noted for the stadium",
            probability_adjustment=0.05,
            confidence=0.6,
        )

        adjusted = _apply_context_adjustment(analyses, insight)

        assert adjusted[0].metadata["context_adjustment"] == pytest.approx(0.03, abs=1e-6)
        assert adjusted[0].metadata["context_adjustment_clipped"] is False

    def test_metadata_records_clipping(self):
        """When clipped, metadata shows raw vs effective adjustment."""
        analyses = _make_analyses(predictions=(0.50,), anomaly_flags=(False,))
        insight = ContextInsight(
            match_id="fixture_100",
            rationale="Very strong signal from Gemini about team conditions",
            probability_adjustment=0.25,
            confidence=0.5,  # raw = 0.125 → clipped to 0.05
        )

        adjusted = _apply_context_adjustment(analyses, insight)

        assert adjusted[0].metadata["context_adjustment"] == pytest.approx(0.05, abs=1e-6)
        assert adjusted[0].metadata["context_adjustment_raw"] == pytest.approx(0.125, abs=1e-6)
        assert adjusted[0].metadata["context_adjustment_clipped"] is True


# ---------------------------------------------------------------------------
# Orchestrator Round 2 integration
# ---------------------------------------------------------------------------

class TestOrchestratorRound2:

    def _mock_round1a_agent(self, role, prediction, confidence=0.7, anomaly=False):
        agent = MagicMock()
        agent.ROLE = role
        analysis = AgentAnalysis(
            agent_id=role,
            match_id="fixture_100",
            market_id=MarketType.MATCH_WINNER,
            prediction=prediction,
            confidence=confidence,
            anomaly_flag=anomaly,
            anomaly_context="xG divergence detected" if anomaly else None,
        )
        agent.analyze_async = AsyncMock(return_value=analysis)
        return agent

    def _mock_context_agent(self, adjustment=0.05, confidence=0.8):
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

    def test_escalation_invokes_context_agent(self):
        """When escalation triggers, ContextAgent is called."""
        # High prediction + high odds → edge > 10% → escalation
        agents = [
            self._mock_round1a_agent(AgentRole.FORM, prediction=0.65, anomaly=True),
        ]
        ctx_agent, insight = self._mock_context_agent(adjustment=0.05)

        orch = DebateOrchestrator(
            agents=agents,
            context_agent=ctx_agent,
        )

        result = orch.run_debate_sync(
            MagicMock(),
            fixture_id=100,
            market_id=MarketType.MATCH_WINNER,
            decimal_odds=2.5,
            track_records=_default_tracks(),
        )

        ctx_agent.analyze_async.assert_called_once()
        assert isinstance(result, ConsensusResult)
        assert result.escalated is True
        assert result.context_insight is not None
        assert result.context_insight.probability_adjustment == 0.05

    def test_no_escalation_skips_context_agent(self):
        """When no escalation, ContextAgent is NOT called."""
        # Low prediction → low edge → no escalation
        agents = [
            self._mock_round1a_agent(AgentRole.FORM, prediction=0.40),
        ]
        ctx_agent, _ = self._mock_context_agent()

        orch = DebateOrchestrator(
            agents=agents,
            context_agent=ctx_agent,
        )

        result = orch.run_debate_sync(
            MagicMock(),
            fixture_id=100,
            market_id=MarketType.MATCH_WINNER,
            decimal_odds=2.0,  # edge = 0.40*2.0-1.0 = -0.2 → no escalation
            track_records=_default_tracks(),
        )

        ctx_agent.analyze_async.assert_not_called()
        assert isinstance(result, ConsensusResult)
        assert result.escalated is False
        assert result.context_insight is None

    def test_context_adjustment_modifies_consensus_probability(self):
        """ContextAgent adjustment should shift consensus, capped at ±0.05."""
        agents = [
            self._mock_round1a_agent(AgentRole.FORM, prediction=0.60, anomaly=True),
        ]
        # adj=0.10*1.0=0.10 → clipped to 0.05
        ctx_agent, _ = self._mock_context_agent(adjustment=0.10, confidence=1.0)

        orch = DebateOrchestrator(
            agents=agents,
            context_agent=ctx_agent,
        )

        result = orch.run_debate_sync(
            MagicMock(),
            fixture_id=100,
            market_id=MarketType.MATCH_WINNER,
            decimal_odds=2.5,
            track_records=_default_tracks(),
        )

        assert isinstance(result, ConsensusResult)
        # Original prediction=0.60, clipped adj=0.05 → adjusted=0.65
        assert result.consensus_probability == pytest.approx(0.65, abs=1e-4)

    def test_context_agent_failure_continues_without_adjustment(self):
        """If ContextAgent fails, consensus proceeds with original predictions."""
        agents = [
            self._mock_round1a_agent(AgentRole.FORM, prediction=0.65, anomaly=True),
        ]
        mock_ctx = MagicMock(spec=ContextAgent)
        mock_ctx.analyze_async = AsyncMock(return_value=None)

        orch = DebateOrchestrator(
            agents=agents,
            context_agent=mock_ctx,
        )

        result = orch.run_debate_sync(
            MagicMock(),
            fixture_id=100,
            market_id=MarketType.MATCH_WINNER,
            decimal_odds=2.5,
            track_records=_default_tracks(),
        )

        assert isinstance(result, ConsensusResult)
        # No adjustment applied — prediction stays at 0.65
        assert result.consensus_probability == pytest.approx(0.65, abs=1e-4)

    def test_escalation_rationale_includes_context_info(self):
        """Rationale should mention escalation, ContextAgent adj, and clipping."""
        agents = [
            self._mock_round1a_agent(AgentRole.FORM, prediction=0.65, anomaly=True),
        ]
        # adj=0.08*0.9=0.072 → clipped to 0.05
        ctx_agent, _ = self._mock_context_agent(adjustment=0.08, confidence=0.9)

        orch = DebateOrchestrator(
            agents=agents,
            context_agent=ctx_agent,
        )

        result = orch.run_debate_sync(
            MagicMock(),
            fixture_id=100,
            market_id=MarketType.MATCH_WINNER,
            decimal_odds=2.5,
            track_records=_default_tracks(),
        )

        assert isinstance(result, ConsensusResult)
        assert "ESCALATION" in result.rationale
        assert "ContextAgent" in result.rationale
        assert "clipped" in result.rationale

    def test_negative_context_adjustment_lowers_consensus(self):
        """Negative adjustment should lower consensus, capped at -0.05."""
        agents = [
            self._mock_round1a_agent(AgentRole.FORM, prediction=0.60, anomaly=True),
        ]
        # adj=-0.10*1.0=-0.10 → clipped to -0.05
        ctx_agent, _ = self._mock_context_agent(adjustment=-0.10, confidence=1.0)

        orch = DebateOrchestrator(
            agents=agents,
            context_agent=ctx_agent,
        )

        result = orch.run_debate_sync(
            MagicMock(),
            fixture_id=100,
            market_id=MarketType.MATCH_WINNER,
            decimal_odds=2.5,
            track_records=_default_tracks(),
        )

        assert isinstance(result, ConsensusResult)
        # 0.60 + (-0.05) = 0.55
        assert result.consensus_probability == pytest.approx(0.55, abs=1e-4)

    def test_multiple_agents_with_context_adjustment(self):
        """Context adjustment applies uniformly to all agents before consensus."""
        agents = [
            self._mock_round1a_agent(AgentRole.FORM, prediction=0.55, anomaly=True),
            self._mock_round1a_agent(AgentRole.TACTICAL, prediction=0.60),
        ]
        ctx_agent, _ = self._mock_context_agent(adjustment=0.05, confidence=1.0)

        orch = DebateOrchestrator(
            agents=agents,
            context_agent=ctx_agent,
        )

        result = orch.run_debate_sync(
            MagicMock(),
            fixture_id=100,
            market_id=MarketType.MATCH_WINNER,
            decimal_odds=2.5,
            track_records=_default_tracks(),
        )

        assert isinstance(result, ConsensusResult)
        # Adjusted predictions: 0.60 and 0.65 → consensus is their weighted avg
        assert result.consensus_probability > 0.55  # shifted up from original

    def test_debate_session_consistency(self):
        """DebateSession contract: escalated=True requires round_2 context."""
        agents = [
            self._mock_round1a_agent(AgentRole.FORM, prediction=0.65, anomaly=True),
        ]
        ctx_agent, _ = self._mock_context_agent(adjustment=0.05)

        orch = DebateOrchestrator(
            agents=agents,
            context_agent=ctx_agent,
        )

        result = orch.run_debate_sync(
            MagicMock(),
            fixture_id=100,
            market_id=MarketType.MATCH_WINNER,
            decimal_odds=2.5,
            track_records=_default_tracks(),
        )

        assert isinstance(result, ConsensusResult)
        assert result.escalated is True
        assert result.context_insight is not None
        # Validates Pydantic contract: context_insight present ↔ escalated=True
        validated = ConsensusResult.model_validate(result.model_dump())
        assert validated.escalated is True


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------

class TestContextEdgeCases:

    def _mock_conn(self):
        conn = MagicMock()
        mock_row = {"home_team": "TeamA", "away_team": "TeamB", "league_id": 78, "kickoff_utc": "2026-03-14T15:30:00Z"}
        conn.execute.return_value.fetchone.return_value = mock_row
        return conn

    def test_missing_fields_in_gemini_response(self):
        """Gemini returns minimal response — defaults should fill gaps."""
        mock_client = MagicMock()
        mock_response = MagicMock()
        mock_response.text = json.dumps({
            "probability_adjustment": 0.03,
            "rationale": "Minor weather concern for the match stadium area",
            "confidence": 0.4,
            # No tools_used or sources
        })
        mock_client.models.generate_content.return_value = mock_response

        agent = ContextAgent(client=mock_client)
        insight = agent.analyze(
            self._mock_conn(),
            analyses=_make_analyses(),
            escalation=_make_escalation(),
            fixture_id=100,
            match_id="fixture_100",
        )

        assert insight is not None
        assert insight.tools_used == []
        assert insight.sources == []

    def test_gemini_returns_invalid_json(self):
        """Gemini returns non-JSON — should gracefully fail."""
        mock_client = MagicMock()
        mock_response = MagicMock()
        mock_response.text = "This is not valid JSON at all"
        mock_client.models.generate_content.return_value = mock_response

        agent = ContextAgent(client=mock_client)
        insight = agent.analyze(
            self._mock_conn(),
            analyses=_make_analyses(),
            escalation=_make_escalation(),
            fixture_id=100,
            match_id="fixture_100",
        )

        assert insight is None

    def test_lazy_client_creation_without_api_key(self):
        """Without GEMINI_API_KEY, lazy init returns None client."""
        agent = ContextAgent()  # No client passed
        # Clear env just in case
        with patch.dict("os.environ", {}, clear=True):
            agent._client_initialized = False
            insight = agent.analyze(
                self._mock_conn(),
                analyses=_make_analyses(),
                escalation=_make_escalation(),
                fixture_id=100,
                match_id="fixture_100",
            )
        assert insight is None


# ---------------------------------------------------------------------------
# Fixture metadata resolution
# ---------------------------------------------------------------------------

class TestResolveFixtureMetadata:

    def test_returns_metadata_from_db(self):
        """Resolves real team names and league from fixtures_results."""
        import sqlite3
        conn = sqlite3.connect(":memory:")
        conn.execute(
            "CREATE TABLE fixtures_results ("
            "fixture_id INTEGER PRIMARY KEY, home_team TEXT, away_team TEXT, "
            "league_id INTEGER, kickoff_utc TEXT, status TEXT)"
        )
        conn.execute(
            "INSERT INTO fixtures_results VALUES (100, 'Dortmund', 'Augsburg', 78, '2026-03-14T15:30:00Z', 'NS')"
        )
        conn.commit()

        meta = _resolve_fixture_metadata(conn, 100)

        assert meta["home_team"] == "Dortmund"
        assert meta["away_team"] == "Augsburg"
        assert meta["league_name"] == "Bundesliga"
        assert "2026-03-14" in meta["kickoff_utc"]
        conn.close()

    def test_returns_fallback_when_not_found(self):
        """Returns generic fallback when fixture_id not in DB."""
        import sqlite3
        conn = sqlite3.connect(":memory:")
        conn.execute(
            "CREATE TABLE fixtures_results ("
            "fixture_id INTEGER PRIMARY KEY, home_team TEXT, away_team TEXT, "
            "league_id INTEGER, kickoff_utc TEXT, status TEXT)"
        )
        conn.commit()

        meta = _resolve_fixture_metadata(conn, 999)

        assert meta["home_team"] == "Unknown"
        assert meta["away_team"] == "Unknown"
        assert meta["league_name"] == "Unknown League"
        conn.close()

    def test_unknown_league_id_shows_numeric(self):
        """League not in LEAGUES registry shows 'League {id}'."""
        import sqlite3
        conn = sqlite3.connect(":memory:")
        conn.execute(
            "CREATE TABLE fixtures_results ("
            "fixture_id INTEGER PRIMARY KEY, home_team TEXT, away_team TEXT, "
            "league_id INTEGER, kickoff_utc TEXT, status TEXT)"
        )
        conn.execute(
            "INSERT INTO fixtures_results VALUES (200, 'TeamX', 'TeamY', 9999, '2026-01-01', 'NS')"
        )
        conn.commit()

        meta = _resolve_fixture_metadata(conn, 200)

        assert meta["league_name"] == "League 9999"
        conn.close()
