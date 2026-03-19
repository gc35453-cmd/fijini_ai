# tests/test_agents_form_unit.py
"""Unit tests for FormAgent.

Tests model loading, prediction mapping, confidence calculation,
and graceful handling of missing data.
"""
import math
from unittest.mock import MagicMock, patch

import numpy as np
import pytest

from backend.agents.form_agent import FormAgent, _entropy_confidence
from backend.agents.schemas import AgentAnalysis, AgentRole, MarketType


# ---------------------------------------------------------------------------
# Entropy-based confidence
# ---------------------------------------------------------------------------

class TestEntropyConfidence:

    def test_uniform_distribution(self):
        """Uniform probs ⟹ confidence ≈ 0."""
        c = _entropy_confidence([1 / 3, 1 / 3, 1 / 3])
        assert abs(c) < 0.01

    def test_deterministic(self):
        """One-hot ⟹ confidence = 1."""
        c = _entropy_confidence([1.0, 0.0, 0.0])
        assert c == 1.0

    def test_binary_confident(self):
        """Highly skewed binary ⟹ high confidence."""
        c = _entropy_confidence([0.95, 0.05])
        assert c > 0.6

    def test_binary_uniform(self):
        """50/50 binary ⟹ confidence ≈ 0."""
        c = _entropy_confidence([0.5, 0.5])
        assert abs(c) < 0.01

    def test_single_class(self):
        """Single class ⟹ confidence = 1."""
        c = _entropy_confidence([1.0])
        assert c == 1.0

    def test_clamped_to_unit(self):
        """Result is always in [0, 1]."""
        for probs in [[0.9, 0.1], [0.5, 0.3, 0.2], [0.33, 0.33, 0.34]]:
            c = _entropy_confidence(probs)
            assert 0.0 <= c <= 1.0


# ---------------------------------------------------------------------------
# FormAgent.analyze — mocked model
# ---------------------------------------------------------------------------

def _mock_bundle(market_id: int = 1, schema_version: str = "b3_v3"):
    """Create a mock model bundle that returns controlled probabilities."""
    model = MagicMock()

    if market_id == 1:
        # Market 1: home=0.50, draw=0.25, away=0.25
        model.predict_proba.return_value = np.array([[0.50, 0.25, 0.25]])
        class_order = ["home", "draw", "away"]
    elif market_id == 5:
        # Market 5: over=0.60, under=0.40
        model.predict_proba.return_value = np.array([[0.60, 0.40]])
        class_order = ["over", "under"]
    else:
        # Market 8: yes=0.55, no=0.45
        model.predict_proba.return_value = np.array([[0.55, 0.45]])
        class_order = ["yes", "no"]

    bundle = {
        "model": model,
        "metadata": {
            "schema_version": schema_version,
            "market_id": market_id,
            "feature_names": [f"feat_{i}" for i in range(5)],
            "class_order": class_order,
            "windows": [5, 10],
            "calibration_method": "sigmoid",
        },
    }
    return bundle


def _mock_feature_vector(feature_names):
    """Return a dict of zeros matching feature_names."""
    return {fn: 0.0 for fn in feature_names}


class TestFormAgentAnalyze:

    @patch("backend.agents.form_agent.build_b3_runtime_feature_vector")
    @patch("backend.agents.form_agent.get_market_bundle")
    @patch("backend.agents.form_agent._resolve_league_id", return_value=78)
    def test_market_1_produces_valid_analysis(self, _league, mock_bundle, mock_fv):
        bundle = _mock_bundle(market_id=1)
        mock_bundle.return_value = (bundle, None)
        mock_fv.return_value = _mock_feature_vector(bundle["metadata"]["feature_names"])

        agent = FormAgent()
        result = agent.analyze(
            MagicMock(),  # conn
            fixture_id=12345,
            market_id=MarketType.MATCH_WINNER,
        )

        assert isinstance(result, AgentAnalysis)
        assert result.agent_id == AgentRole.FORM
        assert result.match_id == "fixture_12345"
        assert result.market_id == MarketType.MATCH_WINNER
        assert result.prediction == 0.50  # P(home)
        assert 0.0 <= result.confidence <= 1.0
        assert result.metadata["schema_version"] == "b3_v3"
        assert result.metadata["league_id"] == 78
        assert "prob_map" in result.metadata
        assert abs(sum(result.metadata["prob_map"].values()) - 1.0) < 1e-6

    @patch("backend.agents.form_agent.build_b3_runtime_feature_vector")
    @patch("backend.agents.form_agent.get_market_bundle")
    @patch("backend.agents.form_agent._resolve_league_id", return_value=39)
    def test_market_5_prediction(self, _league, mock_bundle, mock_fv):
        bundle = _mock_bundle(market_id=5)
        mock_bundle.return_value = (bundle, None)
        mock_fv.return_value = _mock_feature_vector(bundle["metadata"]["feature_names"])

        agent = FormAgent()
        result = agent.analyze(
            MagicMock(),
            fixture_id=99999,
            market_id=MarketType.OVER_UNDER_25,
        )

        assert isinstance(result, AgentAnalysis)
        assert result.prediction == 0.60  # P(over)
        assert result.market_id == MarketType.OVER_UNDER_25

    @patch("backend.agents.form_agent.build_b3_runtime_feature_vector")
    @patch("backend.agents.form_agent.get_market_bundle")
    @patch("backend.agents.form_agent._resolve_league_id", return_value=140)
    def test_market_8_prediction(self, _league, mock_bundle, mock_fv):
        bundle = _mock_bundle(market_id=8)
        mock_bundle.return_value = (bundle, None)
        mock_fv.return_value = _mock_feature_vector(bundle["metadata"]["feature_names"])

        agent = FormAgent()
        result = agent.analyze(
            MagicMock(),
            fixture_id=88888,
            market_id=MarketType.BTTS,
        )

        assert isinstance(result, AgentAnalysis)
        assert result.prediction == 0.55  # P(BTTS yes)

    @patch("backend.agents.form_agent.get_market_bundle")
    @patch("backend.agents.form_agent._resolve_league_id", return_value=78)
    def test_returns_none_when_bundle_missing(self, _league, mock_bundle):
        mock_bundle.return_value = (None, "B2_MODEL_NOT_FOUND")

        agent = FormAgent()
        result = agent.analyze(MagicMock(), fixture_id=1, market_id=MarketType.MATCH_WINNER)
        assert result is None

    @patch("backend.agents.form_agent.build_b3_runtime_feature_vector")
    @patch("backend.agents.form_agent.get_market_bundle")
    @patch("backend.agents.form_agent._resolve_league_id", return_value=78)
    def test_returns_none_when_feature_vector_unavailable(self, _league, mock_bundle, mock_fv):
        bundle = _mock_bundle(market_id=1)
        mock_bundle.return_value = (bundle, None)
        mock_fv.return_value = None

        agent = FormAgent()
        result = agent.analyze(MagicMock(), fixture_id=1, market_id=MarketType.MATCH_WINNER)
        assert result is None

    @patch("backend.agents.form_agent.get_market_bundle")
    @patch("backend.agents.form_agent._resolve_league_id", return_value=78)
    def test_returns_none_for_non_b3_schema(self, _league, mock_bundle):
        bundle = _mock_bundle(market_id=1, schema_version="b2_v1")
        mock_bundle.return_value = (bundle, None)

        agent = FormAgent()
        result = agent.analyze(MagicMock(), fixture_id=1, market_id=MarketType.MATCH_WINNER)
        assert result is None

    @patch("backend.agents.form_agent.build_b3_runtime_feature_vector")
    @patch("backend.agents.form_agent.get_market_bundle")
    @patch("backend.agents.form_agent._resolve_league_id", return_value=78)
    def test_confidence_reflects_certainty(self, _league, mock_bundle, mock_fv):
        """A decisive model (one high prob) should yield higher confidence."""
        bundle = _mock_bundle(market_id=1)
        # Override to make very decisive
        bundle["model"].predict_proba.return_value = np.array([[0.85, 0.10, 0.05]])
        mock_bundle.return_value = (bundle, None)
        mock_fv.return_value = _mock_feature_vector(bundle["metadata"]["feature_names"])

        agent = FormAgent()
        result = agent.analyze(MagicMock(), fixture_id=1, market_id=MarketType.MATCH_WINNER)

        assert isinstance(result, AgentAnalysis)
        assert result.confidence > 0.3  # should be noticeably above 0

    @patch("backend.agents.form_agent.build_b3_runtime_feature_vector")
    @patch("backend.agents.form_agent.get_market_bundle")
    @patch("backend.agents.form_agent._resolve_league_id", return_value=78)
    def test_b3_v1_schema_accepted(self, _league, mock_bundle, mock_fv):
        """FormAgent should also handle b3_v1 schema."""
        bundle = _mock_bundle(market_id=1, schema_version="b3_v1")
        mock_bundle.return_value = (bundle, None)
        mock_fv.return_value = _mock_feature_vector(bundle["metadata"]["feature_names"])

        agent = FormAgent()
        result = agent.analyze(MagicMock(), fixture_id=1, market_id=MarketType.MATCH_WINNER)
        assert isinstance(result, AgentAnalysis)
        assert result.metadata["schema_version"] == "b3_v1"
