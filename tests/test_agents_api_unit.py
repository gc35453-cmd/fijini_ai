# tests/test_agents_api_unit.py
"""Unit tests for the /agents/predict/{match_id} endpoint.

Tests: cache hit/miss, escalation gate, Pydantic response validation,
error handling, and auth enforcement.
"""
from datetime import datetime, timezone, timedelta
from unittest.mock import AsyncMock, MagicMock, patch
import json

import fakeredis
import pytest
from fastapi.testclient import TestClient

from backend.agents.cache import compute_cache_key, compute_ttl, cache_set
from backend.agents.escalation import evaluate_escalation
from backend.agents.schemas import (
    AgentAnalysis,
    AgentRole,
    ConsensusResult,
    EscalationReason,
    MarketType,
    NoBetSignal,
)
from backend.deps.auth import get_current_user
from backend.main import app


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def _override_auth():
    """Bypass JWT auth for all tests in this module."""
    app.dependency_overrides[get_current_user] = lambda: object()
    yield
    app.dependency_overrides.pop(get_current_user, None)


@pytest.fixture()
def fake_redis():
    return fakeredis.FakeRedis(decode_responses=True)


@pytest.fixture()
def _consensus_result():
    """A valid ConsensusResult for mocking."""
    return ConsensusResult(
        match_id="fixture_12345",
        market_id=MarketType.MATCH_WINNER,
        consensus_probability=0.58,
        is_bet_recommended=True,
        kelly_fraction=0.02,
        rationale="Positive edge from 1 agents",
        impact_matrix={"FormAgent": 0.0},
        participating_agents=[AgentRole.FORM],
    )


@pytest.fixture()
def _no_bet_signal():
    """A valid NoBetSignal for mocking."""
    return NoBetSignal(
        match_id="fixture_12345",
        market_id=MarketType.MATCH_WINNER,
        reason="All agents below minimum track score threshold",
        agent_predictions={"FormAgent": 0.55},
    )


# ---------------------------------------------------------------------------
# Endpoint — basic flow (mocked orchestrator)
# ---------------------------------------------------------------------------

class TestPredictEndpoint:

    @patch("backend.routers.agents._get_redis_client", return_value=None)
    @patch("backend.routers.agents.DebateOrchestrator")
    def test_returns_consensus_result(self, MockOrch, _redis, _consensus_result):
        """Happy path: orchestrator returns ConsensusResult."""
        instance = MockOrch.return_value
        instance.run_debate = AsyncMock(return_value=_consensus_result)

        client = TestClient(app)
        resp = client.get("/agents/predict/12345?market_id=1&decimal_odds=2.10")

        assert resp.status_code == 200
        data = resp.json()
        assert data["match_id"] == "fixture_12345"
        assert data["is_bet_recommended"] is True
        assert data["kelly_fraction"] <= 0.05
        assert "impact_matrix" in data

    @patch("backend.routers.agents._get_redis_client", return_value=None)
    @patch("backend.routers.agents.DebateOrchestrator")
    def test_returns_no_bet_signal(self, MockOrch, _redis, _no_bet_signal):
        """Abort condition: orchestrator returns NoBetSignal."""
        instance = MockOrch.return_value
        instance.run_debate = AsyncMock(return_value=_no_bet_signal)

        client = TestClient(app)
        resp = client.get("/agents/predict/12345?market_id=1&decimal_odds=2.10")

        assert resp.status_code == 200
        data = resp.json()
        assert data["reason"] == "All agents below minimum track score threshold"
        assert "agent_predictions" in data

    @patch("backend.routers.agents._get_redis_client", return_value=None)
    @patch("backend.routers.agents.DebateOrchestrator")
    def test_invalid_market_returns_400(self, MockOrch, _redis):
        """Unsupported market_id ⟹ 400."""
        client = TestClient(app)
        resp = client.get("/agents/predict/12345?market_id=99&decimal_odds=2.10")
        assert resp.status_code == 400
        assert "Unsupported market_id" in resp.json()["detail"]

    @patch("backend.routers.agents._get_redis_client", return_value=None)
    @patch("backend.routers.agents.DebateOrchestrator")
    def test_missing_odds_returns_422(self, MockOrch, _redis):
        """Missing decimal_odds ⟹ 422."""
        client = TestClient(app)
        resp = client.get("/agents/predict/12345?market_id=1")
        assert resp.status_code == 422

    @patch("backend.routers.agents._get_redis_client", return_value=None)
    @patch("backend.routers.agents.DebateOrchestrator")
    def test_odds_below_1_returns_422(self, MockOrch, _redis):
        """decimal_odds ≤ 1.0 ⟹ 422 (FastAPI Query validation)."""
        client = TestClient(app)
        resp = client.get("/agents/predict/12345?market_id=1&decimal_odds=0.95")
        assert resp.status_code == 422

    @patch("backend.routers.agents._get_redis_client", return_value=None)
    @patch("backend.routers.agents.DebateOrchestrator")
    def test_all_three_markets(self, MockOrch, _redis, _consensus_result):
        """Endpoint accepts all 3 supported markets."""
        instance = MockOrch.return_value
        instance.run_debate = AsyncMock(return_value=_consensus_result)
        client = TestClient(app)

        for mid in [1, 5, 8]:
            resp = client.get(f"/agents/predict/12345?market_id={mid}&decimal_odds=2.00")
            assert resp.status_code == 200


# ---------------------------------------------------------------------------
# Cache integration
# ---------------------------------------------------------------------------

class TestCacheIntegration:

    def test_cache_key_includes_odds_hash(self):
        """Different odds ⟹ different cache keys."""
        k1 = compute_cache_key(100, MarketType.MATCH_WINNER, 2.10)
        k2 = compute_cache_key(100, MarketType.MATCH_WINNER, 2.50)
        assert k1 != k2

    def test_cache_key_stable_for_same_input(self):
        """Same input ⟹ same cache key."""
        k1 = compute_cache_key(100, MarketType.MATCH_WINNER, 2.10)
        k2 = compute_cache_key(100, MarketType.MATCH_WINNER, 2.10)
        assert k1 == k2

    def test_cache_key_differs_by_market(self):
        """Different market ⟹ different cache key."""
        k1 = compute_cache_key(100, MarketType.MATCH_WINNER, 2.10)
        k5 = compute_cache_key(100, MarketType.OVER_UNDER_25, 2.10)
        assert k1 != k5

    def test_cache_set_and_get_consensus(self, fake_redis, _consensus_result):
        """Round-trip: set then get a ConsensusResult."""
        from backend.agents.cache import cache_get, cache_set

        key = "debate:v1:100:1:abc12345"
        cache_set(fake_redis, key, _consensus_result, ttl=300)
        cached = cache_get(fake_redis, key)

        assert cached is not None
        assert isinstance(cached, ConsensusResult)
        assert cached.match_id == _consensus_result.match_id
        assert cached.kelly_fraction == _consensus_result.kelly_fraction

    def test_cache_set_and_get_no_bet(self, fake_redis, _no_bet_signal):
        """Round-trip: set then get a NoBetSignal."""
        from backend.agents.cache import cache_get, cache_set

        key = "debate:v1:100:1:abc12345"
        cache_set(fake_redis, key, _no_bet_signal, ttl=300)
        cached = cache_get(fake_redis, key)

        assert cached is not None
        assert isinstance(cached, NoBetSignal)
        assert cached.reason == _no_bet_signal.reason

    def test_cache_miss_returns_none(self, fake_redis):
        """Missing key ⟹ None."""
        from backend.agents.cache import cache_get

        cached = cache_get(fake_redis, "nonexistent:key")
        assert cached is None

    def test_cache_none_client_is_noop(self, _consensus_result):
        """redis_client=None ⟹ set/get are no-ops."""
        from backend.agents.cache import cache_get, cache_set

        cache_set(None, "key", _consensus_result, ttl=300)
        assert cache_get(None, "key") is None


# ---------------------------------------------------------------------------
# Dynamic TTL
# ---------------------------------------------------------------------------

class TestDynamicTTL:

    def test_ttl_far_from_kickoff(self):
        """Far from kickoff ⟹ TTL = 14400 (capped)."""
        ko = datetime.now(timezone.utc) + timedelta(hours=10)
        ttl = compute_ttl(ko)
        assert ttl == 14400

    def test_ttl_close_to_kickoff(self):
        """5 min to kickoff ⟹ TTL ≈ 300."""
        ko = datetime.now(timezone.utc) + timedelta(minutes=5, seconds=5)
        ttl = compute_ttl(ko)
        assert 295 <= ttl <= 305

    def test_ttl_very_close_to_kickoff(self):
        """0.5 min to kickoff ⟹ TTL = 60 (floor)."""
        ko = datetime.now(timezone.utc) + timedelta(seconds=30)
        ttl = compute_ttl(ko)
        assert ttl == 60

    def test_ttl_past_kickoff(self):
        """Kickoff already happened ⟹ TTL = 60 (floor)."""
        ko = datetime.now(timezone.utc) - timedelta(minutes=30)
        ttl = compute_ttl(ko)
        assert ttl == 60

    def test_ttl_none_kickoff(self):
        """Unknown kickoff ⟹ TTL = 14400 (default max)."""
        ttl = compute_ttl(None)
        assert ttl == 14400


# ---------------------------------------------------------------------------
# Escalation gate
# ---------------------------------------------------------------------------

class TestEscalationGate:

    def _analysis(self, prediction=0.55, anomaly=False, context=None):
        return AgentAnalysis(
            agent_id=AgentRole.FORM,
            match_id="fixture_100",
            market_id=MarketType.MATCH_WINNER,
            prediction=prediction,
            confidence=0.8,
            anomaly_flag=anomaly,
            anomaly_context=context,
        )

    def test_no_escalation_normal(self):
        """Normal conditions ⟹ no escalation."""
        analyses = [self._analysis(prediction=0.50)]
        decision = evaluate_escalation(analyses, decimal_odds=2.0)
        assert decision.should_escalate is False
        assert decision.reasons == []

    def test_escalation_high_edge(self):
        """Edge > 10% ⟹ escalation with HIGH_EDGE reason."""
        analyses = [self._analysis(prediction=0.70)]
        # edge = 0.70 * 2.5 - 1 = 0.75
        decision = evaluate_escalation(analyses, decimal_odds=2.5)
        assert decision.should_escalate is True
        assert EscalationReason.HIGH_EDGE in decision.reasons

    def test_escalation_anomaly_flag(self):
        """Anomaly flag ⟹ escalation with ANOMALY_FLAG reason."""
        analyses = [self._analysis(prediction=0.50, anomaly=True, context="odds spike")]
        decision = evaluate_escalation(analyses, decimal_odds=2.0)
        assert decision.should_escalate is True
        assert EscalationReason.ANOMALY_FLAG in decision.reasons

    def test_escalation_both_reasons(self):
        """High edge + anomaly ⟹ both reasons."""
        analyses = [self._analysis(prediction=0.80, anomaly=True, context="line reversal")]
        decision = evaluate_escalation(analyses, decimal_odds=3.0)
        assert decision.should_escalate is True
        assert EscalationReason.HIGH_EDGE in decision.reasons
        assert EscalationReason.ANOMALY_FLAG in decision.reasons

    def test_pre_consensus_probability_average(self):
        """Pre-consensus prob = simple average of predictions."""
        analyses = [
            self._analysis(prediction=0.40),
            AgentAnalysis(
                agent_id=AgentRole.TACTICAL,
                match_id="fixture_100",
                market_id=MarketType.MATCH_WINNER,
                prediction=0.60,
                confidence=0.7,
            ),
        ]
        decision = evaluate_escalation(analyses, decimal_odds=2.0)
        assert abs(decision.pre_consensus_probability - 0.50) < 1e-4

    def test_empty_analyses_no_escalation(self):
        """No analyses ⟹ no escalation."""
        decision = evaluate_escalation([], decimal_odds=2.0)
        assert decision.should_escalate is False

    def test_edge_below_threshold(self):
        """Edge below threshold ⟹ no escalation."""
        # 0.54 * 2.0 - 1 = 0.08 < 0.10
        analyses = [self._analysis(prediction=0.54)]
        decision = evaluate_escalation(analyses, decimal_odds=2.0, edge_threshold=0.10)
        assert decision.should_escalate is False

    def test_edge_just_above_boundary(self):
        """Edge just above threshold ⟹ escalation."""
        # 0.56 * 2.0 - 1 = 0.12 > 0.10
        analyses = [self._analysis(prediction=0.56)]
        decision = evaluate_escalation(analyses, decimal_odds=2.0, edge_threshold=0.10)
        assert decision.should_escalate is True


# ---------------------------------------------------------------------------
# Auth enforcement
# ---------------------------------------------------------------------------

class TestAuthEnforcement:

    def test_unauthenticated_returns_401(self):
        """Without auth override, endpoint requires JWT."""
        # Temporarily remove the override
        app.dependency_overrides.pop(get_current_user, None)
        try:
            client = TestClient(app)
            resp = client.get("/agents/predict/12345?market_id=1&decimal_odds=2.0")
            assert resp.status_code == 401
        finally:
            # Restore for other tests
            app.dependency_overrides[get_current_user] = lambda: object()
