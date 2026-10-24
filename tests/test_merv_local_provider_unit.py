# tests/test_merv_local_provider_unit.py
"""Unit tests for MervLocalProvider — local LLM context provider.

All LLM calls are mocked — no actual model file or llama-cpp-python required.
Tests validate:
- Local prompt construction (no Google Search references)
- JSON response parsing and clamping
- Traceability defaults (tools_used, sources)
- max_tokens and temperature passed correctly
- Graceful fallback when model or dependency missing
- Seed parsing
- analyze_async threading
- Provider dispatch in ContextAgent
"""
import asyncio
import json
import os
import sqlite3
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch, PropertyMock

import pytest

import backend.agents.merv_local_provider as merv_local_provider_module
from backend.agents.context_agent import ContextAgent, GeminiContextProvider
from backend.agents.merv_local_provider import (
    MervLocalProvider,
    _build_local_prompt,
    get_merv_local_provider,
)
from backend.agents.context_utils import clamp, resolve_fixture_metadata
from backend.agents.schemas import (
    AgentAnalysis,
    AgentRole,
    ContextInsight,
    EscalationDecision,
    EscalationReason,
    MarketType,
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


def _mock_conn():
    """Create a mock conn that returns fixture metadata."""
    conn = MagicMock()
    mock_row = {
        "home_team": "TeamA",
        "away_team": "TeamB",
        "league_id": 78,
        "kickoff_utc": "2026-03-14T15:30:00Z",
    }
    conn.execute.return_value.fetchone.return_value = mock_row
    return conn


def _llm_response(adjustment=0.05, rationale="Anomaly flag suggests data divergence, minor concern", confidence=0.7):
    """Create a mock LLM completion response."""
    json_text = json.dumps({
        "probability_adjustment": adjustment,
        "rationale": rationale,
        "confidence": confidence,
    })
    return {
        "choices": [{"text": json_text}],
    }


# ---------------------------------------------------------------------------
# Local prompt tests
# ---------------------------------------------------------------------------

class TestLocalPrompt:

    def test_no_google_search_reference(self):
        """Local prompt must NOT mention Google Search."""
        analyses = _make_analyses()
        escalation = _make_escalation()
        prompt = _build_local_prompt(
            analyses, escalation, "TeamA vs TeamB, Bundesliga, 2026-03-14",
        )
        assert "Google Search" not in prompt
        assert "google_search" not in prompt
        assert "Google" not in prompt

    def test_includes_data_only_instruction(self):
        """Local prompt must explicitly say it has no web access."""
        prompt = _build_local_prompt(
            _make_analyses(), _make_escalation(), "TeamA vs TeamB",
        )
        assert "do NOT have access to the internet" in prompt

    def test_includes_agent_predictions(self):
        prompt = _build_local_prompt(
            _make_analyses(), _make_escalation(), "TeamA vs TeamB",
        )
        assert "FormAgent" in prompt
        assert "TacticalAgent" in prompt

    def test_includes_anomaly_context(self):
        analyses = _make_analyses(anomaly_flags=(False, True))
        prompt = _build_local_prompt(
            analyses, _make_escalation(), "TeamA vs TeamB",
        )
        assert "ANOMALY" in prompt
        assert "xG divergence" in prompt

    def test_includes_escalation_reasons(self):
        escalation = _make_escalation(
            reasons=[EscalationReason.HIGH_EDGE, EscalationReason.ANOMALY_FLAG],
        )
        prompt = _build_local_prompt(
            _make_analyses(), escalation, "TeamA vs TeamB",
        )
        assert "edge_above_threshold" in prompt
        assert "anomaly_detected" in prompt

    def test_includes_abstention_instruction(self):
        prompt = _build_local_prompt(
            _make_analyses(), _make_escalation(), "TeamA vs TeamB",
        )
        assert "probability_adjustment=0.0" in prompt

    def test_includes_match_context(self):
        prompt = _build_local_prompt(
            _make_analyses(), _make_escalation(), "TeamA vs TeamB, Bundesliga"
        )
        assert "TeamA vs TeamB" in prompt
        assert "Bundesliga" in prompt


# ---------------------------------------------------------------------------
# MervLocalProvider with mocked LLM
# ---------------------------------------------------------------------------

class TestMervLocalProviderMocked:

    def _make_provider_with_mock(self, llm_response):
        """Create a MervLocalProvider with a mocked llm."""
        provider = MervLocalProvider(model_path="/fake/model.gguf")

        mock_llm = MagicMock()
        mock_llm.create_completion.return_value = llm_response
        provider._llm = mock_llm
        provider._model_loaded = True
        provider._unavailable = False

        return provider, mock_llm

    def test_successful_analysis(self):
        response = _llm_response(adjustment=0.08, confidence=0.85)
        provider, _ = self._make_provider_with_mock(response)

        # Patch LlamaGrammar import
        with patch("backend.agents.merv_local_provider.MervLocalProvider._get_grammar", return_value=None):
            insight = provider.analyze(
                _mock_conn(),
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

    def test_traceability_defaults(self):
        """tools_used and sources must be populated for local provider."""
        response = _llm_response()
        provider, _ = self._make_provider_with_mock(response)

        with patch("backend.agents.merv_local_provider.MervLocalProvider._get_grammar", return_value=None):
            insight = provider.analyze(
                _mock_conn(),
                analyses=_make_analyses(),
                escalation=_make_escalation(),
                fixture_id=100,
                match_id="fixture_100",
            )

        assert insight is not None
        assert insight.tools_used == ["local_llm"]
        assert "fixture_metadata" in insight.sources
        assert "agent_analyses" in insight.sources
        assert "escalation_context" in insight.sources

    def test_negative_adjustment(self):
        response = _llm_response(adjustment=-0.12, confidence=0.9)
        provider, _ = self._make_provider_with_mock(response)

        with patch("backend.agents.merv_local_provider.MervLocalProvider._get_grammar", return_value=None):
            insight = provider.analyze(
                _mock_conn(),
                analyses=_make_analyses(),
                escalation=_make_escalation(),
                fixture_id=200,
                match_id="fixture_200",
            )

        assert insight is not None
        assert insight.probability_adjustment == -0.12

    def test_adjustment_clamped_to_max(self):
        response = _llm_response(adjustment=0.8)  # exceeds 0.5
        provider, _ = self._make_provider_with_mock(response)

        with patch("backend.agents.merv_local_provider.MervLocalProvider._get_grammar", return_value=None):
            insight = provider.analyze(
                _mock_conn(),
                analyses=_make_analyses(),
                escalation=_make_escalation(),
                fixture_id=100,
                match_id="fixture_100",
            )

        assert insight is not None
        assert insight.probability_adjustment == 0.5

    def test_adjustment_clamped_to_min(self):
        response = _llm_response(adjustment=-0.7)  # below -0.5
        provider, _ = self._make_provider_with_mock(response)

        with patch("backend.agents.merv_local_provider.MervLocalProvider._get_grammar", return_value=None):
            insight = provider.analyze(
                _mock_conn(),
                analyses=_make_analyses(),
                escalation=_make_escalation(),
                fixture_id=100,
                match_id="fixture_100",
            )

        assert insight is not None
        assert insight.probability_adjustment == -0.5

    def test_confidence_clamped(self):
        response = _llm_response(confidence=1.5)  # exceeds 1.0
        provider, _ = self._make_provider_with_mock(response)

        with patch("backend.agents.merv_local_provider.MervLocalProvider._get_grammar", return_value=None):
            insight = provider.analyze(
                _mock_conn(),
                analyses=_make_analyses(),
                escalation=_make_escalation(),
                fixture_id=100,
                match_id="fixture_100",
            )

        assert insight is not None
        assert insight.confidence == 1.0

    def test_short_rationale_padded(self):
        response = _llm_response(rationale="ok")
        provider, _ = self._make_provider_with_mock(response)

        with patch("backend.agents.merv_local_provider.MervLocalProvider._get_grammar", return_value=None):
            insight = provider.analyze(
                _mock_conn(),
                analyses=_make_analyses(),
                escalation=_make_escalation(),
                fixture_id=100,
                match_id="fixture_100",
            )

        assert insight is not None
        assert len(insight.rationale) >= 10
        assert "Local analysis" in insight.rationale

    def test_inference_failure_returns_none(self):
        provider, mock_llm = self._make_provider_with_mock(_llm_response())
        mock_llm.create_completion.side_effect = RuntimeError("inference error")

        with patch("backend.agents.merv_local_provider.MervLocalProvider._get_grammar", return_value=None):
            insight = provider.analyze(
                _mock_conn(),
                analyses=_make_analyses(),
                escalation=_make_escalation(),
                fixture_id=100,
                match_id="fixture_100",
            )

        assert insight is None

    def test_temperature_and_max_tokens_passed(self):
        """Verify generation params are forwarded to create_completion."""
        response = _llm_response()
        provider = MervLocalProvider(
            model_path="/fake/model.gguf",
            temperature=0.2,
            max_tokens=256,
        )
        mock_llm = MagicMock()
        mock_llm.create_completion.return_value = response
        provider._llm = mock_llm
        provider._model_loaded = True

        with patch("backend.agents.merv_local_provider.MervLocalProvider._get_grammar", return_value=None):
            provider.analyze(
                _mock_conn(),
                analyses=_make_analyses(),
                escalation=_make_escalation(),
                fixture_id=100,
                match_id="fixture_100",
            )

        call_kwargs = mock_llm.create_completion.call_args
        assert call_kwargs.kwargs.get("temperature") == 0.2 or call_kwargs[1].get("temperature") == 0.2
        assert call_kwargs.kwargs.get("max_tokens") == 256 or call_kwargs[1].get("max_tokens") == 256


# ---------------------------------------------------------------------------
# Graceful degradation
# ---------------------------------------------------------------------------

class TestMervGracefulDegradation:

    def test_no_model_path_returns_none(self):
        """Provider without MERV_MODEL_PATH returns None."""
        provider = MervLocalProvider(model_path=None)
        # Clear env to be safe
        with patch.dict(os.environ, {}, clear=True):
            provider._model_loaded = False  # force reload attempt
            insight = provider.analyze(
                _mock_conn(),
                analyses=_make_analyses(),
                escalation=_make_escalation(),
                fixture_id=100,
                match_id="fixture_100",
            )
        assert insight is None

    def test_model_file_not_found_returns_none(self):
        """Provider with nonexistent model file returns None."""
        provider = MervLocalProvider(model_path="/nonexistent/path/model.gguf")
        insight = provider.analyze(
            _mock_conn(),
            analyses=_make_analyses(),
            escalation=_make_escalation(),
            fixture_id=100,
            match_id="fixture_100",
        )
        assert insight is None

    def test_missing_dependency_returns_none(self):
        """CONTEXT_PROVIDER=local + llama-cpp-python not installed → None.

        This is the critical regression test: the debate must continue
        even if the local provider's dependency is missing.
        """
        provider = MervLocalProvider(model_path="/some/model.gguf")
        # Simulate the file existing but import failing
        with patch("os.path.isfile", return_value=True):
            with patch.dict("sys.modules", {"llama_cpp": None}):
                # Reset load state so it attempts to load
                provider._model_loaded = False
                provider._unavailable = False
                insight = provider.analyze(
                    _mock_conn(),
                    analyses=_make_analyses(),
                    escalation=_make_escalation(),
                    fixture_id=100,
                    match_id="fixture_100",
                )
        assert insight is None
        assert provider._unavailable is True

    def test_unavailable_after_first_failure_stays_unavailable(self):
        """Once marked unavailable, subsequent calls skip load."""
        provider = MervLocalProvider(model_path="/nonexistent/model.gguf")
        # First call marks unavailable
        insight1 = provider.analyze(
            _mock_conn(),
            analyses=_make_analyses(),
            escalation=_make_escalation(),
            fixture_id=100,
            match_id="fixture_100",
        )
        assert insight1 is None
        assert provider._unavailable is True

        # Second call skips load entirely
        insight2 = provider.analyze(
            _mock_conn(),
            analyses=_make_analyses(),
            escalation=_make_escalation(),
            fixture_id=100,
            match_id="fixture_100",
        )
        assert insight2 is None


# ---------------------------------------------------------------------------
# Seed parsing
# ---------------------------------------------------------------------------

class TestSeedParsing:

    def test_seed_from_constructor(self):
        provider = MervLocalProvider(model_path="/fake", seed=42)
        assert provider._seed == 42

    def test_seed_from_env(self):
        with patch.dict(os.environ, {"MERV_SEED": "123"}):
            provider = MervLocalProvider(model_path="/fake")
        assert provider._seed == 123

    def test_seed_zero_is_valid(self):
        """seed=0 must NOT be treated as None."""
        provider = MervLocalProvider(model_path="/fake", seed=0)
        assert provider._seed == 0

    def test_seed_zero_from_env(self):
        with patch.dict(os.environ, {"MERV_SEED": "0"}):
            provider = MervLocalProvider(model_path="/fake")
        assert provider._seed == 0

    def test_seed_none_when_not_set(self):
        with patch.dict(os.environ, {}, clear=False):
            env = os.environ.copy()
            env.pop("MERV_SEED", None)
            with patch.dict(os.environ, env, clear=True):
                provider = MervLocalProvider(model_path="/fake")
        assert provider._seed is None

    def test_constructor_seed_overrides_env(self):
        with patch.dict(os.environ, {"MERV_SEED": "99"}):
            provider = MervLocalProvider(model_path="/fake", seed=7)
        assert provider._seed == 7


# ---------------------------------------------------------------------------
# Async
# ---------------------------------------------------------------------------

class TestMervAsync:

    def test_analyze_async_delegates(self):
        """analyze_async delegates to analyze via thread."""
        response = _llm_response(adjustment=0.03)
        provider = MervLocalProvider(model_path="/fake/model.gguf")
        mock_llm = MagicMock()
        mock_llm.create_completion.return_value = response
        provider._llm = mock_llm
        provider._model_loaded = True

        with patch("backend.agents.merv_local_provider.MervLocalProvider._get_grammar", return_value=None):
            insight = asyncio.run(
                provider.analyze_async(
                    _mock_conn(),
                    analyses=_make_analyses(),
                    escalation=_make_escalation(),
                    fixture_id=100,
                    match_id="fixture_100",
                )
            )

        assert insight is not None
        assert insight.probability_adjustment == 0.03


# ---------------------------------------------------------------------------
# Provider dispatch in ContextAgent
# ---------------------------------------------------------------------------

class TestProviderDispatch:

    def setup_method(self):
        # Reset the process-level singleton so dispatch tests stay isolated.
        merv_local_provider_module._SINGLETON = None

    def test_default_is_gemini(self):
        """ContextAgent() without env var defaults to Gemini."""
        with patch.dict(os.environ, {}, clear=False):
            env = os.environ.copy()
            env.pop("CONTEXT_PROVIDER", None)
            with patch.dict(os.environ, env, clear=True):
                agent = ContextAgent()
        assert isinstance(agent._provider, GeminiContextProvider)

    def test_explicit_local_provider_uses_singleton(self):
        agent_one = ContextAgent(provider="local")
        agent_two = ContextAgent(provider="local")
        singleton = get_merv_local_provider()
        assert isinstance(agent_one._provider, MervLocalProvider)
        assert agent_one._provider is singleton
        assert agent_two._provider is singleton

    def test_env_local_provider(self):
        with patch.dict(os.environ, {"CONTEXT_PROVIDER": "local"}):
            agent = ContextAgent()
        assert agent._provider is get_merv_local_provider()

    def test_client_forces_gemini(self):
        """Explicit client → always Gemini, even with CONTEXT_PROVIDER=local."""
        mock_client = MagicMock()
        with patch.dict(os.environ, {"CONTEXT_PROVIDER": "local"}):
            agent = ContextAgent(client=mock_client)
        assert isinstance(agent._provider, GeminiContextProvider)

    def test_local_provider_unavailable_does_not_crash_debate(self):
        """ContextAgent(provider='local') with no model → analyze returns None."""
        agent = ContextAgent(provider="local")
        # Model path not set → unavailable
        conn = _mock_conn()
        insight = agent.analyze(
            conn,
            analyses=_make_analyses(),
            escalation=_make_escalation(),
            fixture_id=100,
            match_id="fixture_100",
        )
        assert insight is None
