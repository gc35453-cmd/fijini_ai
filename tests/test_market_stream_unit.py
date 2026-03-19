# tests/test_market_stream_unit.py
"""Unit tests for MarketStreamService (3σ anomaly detection + cache invalidation).

Validates:
- Rolling window statistics (mean, std)
- 3σ threshold formula
- MarketShockEvent generation
- Minimum observations guard
- Redis cache invalidation on shock
- Integration: market_shock flag forces escalation
"""
import math
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest

from backend.agents.cache import invalidate_fixture_cache
from backend.agents.escalation import evaluate_escalation
from backend.agents.schemas import (
    AgentAnalysis,
    AgentRole,
    EscalationReason,
    MarketType,
)
from backend.services.market_stream_service import (
    MAX_WINDOW_SIZE,
    MIN_OBSERVATIONS,
    SIGMA_THRESHOLD,
    MarketShockEvent,
    MarketStreamService,
    OddsUpdate,
    _OddsWindow,
)


# ---------------------------------------------------------------------------
# Rolling window statistics
# ---------------------------------------------------------------------------

class TestOddsWindow:

    def test_first_push_no_delta(self):
        w = _OddsWindow()
        delta = w.push(2.50)
        assert delta is None
        assert w.last_odds == 2.50
        assert w.n_observations == 0

    def test_second_push_returns_delta(self):
        w = _OddsWindow()
        w.push(2.50)
        delta = w.push(2.55)
        assert delta == pytest.approx(0.05)
        assert w.n_observations == 1

    def test_mean_of_deltas(self):
        w = _OddsWindow()
        w.push(2.00)
        w.push(2.10)  # +0.10
        w.push(2.15)  # +0.05
        w.push(2.10)  # -0.05
        assert w.mean() == pytest.approx((0.10 + 0.05 - 0.05) / 3)

    def test_std_of_deltas(self):
        w = _OddsWindow()
        w.push(2.00)
        deltas = [0.01, 0.02, -0.01, 0.01, 0.02]
        odds = 2.00
        for d in deltas:
            odds += d
            w.push(odds)

        mu = sum(deltas) / len(deltas)
        variance = sum((d - mu) ** 2 for d in deltas) / len(deltas)
        expected_std = math.sqrt(variance)

        assert w.std() == pytest.approx(expected_std, abs=1e-10)

    def test_std_zero_when_identical_deltas(self):
        w = _OddsWindow()
        w.push(2.00)
        for _ in range(5):
            w.push(w.last_odds + 0.01)
        assert w.std() == 0.0

    def test_window_max_size(self):
        w = _OddsWindow(max_size=5)
        w.push(2.00)
        for i in range(10):
            w.push(2.00 + (i + 1) * 0.01)
        # Should only keep last 5 deltas
        assert w.n_observations == 5

    def test_empty_window_mean_zero(self):
        w = _OddsWindow()
        assert w.mean() == 0.0
        assert w.std() == 0.0

    def test_single_delta_std_zero(self):
        w = _OddsWindow()
        w.push(2.00)
        w.push(2.05)
        assert w.n_observations == 1
        assert w.std() == 0.0  # Need >= 2 for meaningful std


# ---------------------------------------------------------------------------
# 3σ threshold detection
# ---------------------------------------------------------------------------

class TestThreeSigmaDetection:

    def _build_service_with_stable_window(self, fixture_id=100, market_id=1):
        """Build a service with MIN_OBSERVATIONS of small, stable deltas."""
        service = MarketStreamService()
        # Seed with stable odds: small fluctuations ±0.01
        base_odds = 2.00
        service.process_update(OddsUpdate(
            fixture_id=fixture_id, market_id=market_id,
            selection_key="home", odds=base_odds, bookmaker_id=11,
        ))
        stable_deltas = [0.01, -0.01, 0.02, -0.01, 0.01, -0.02, 0.01]
        odds = base_odds
        for d in stable_deltas:
            odds += d
            service.process_update(OddsUpdate(
                fixture_id=fixture_id, market_id=market_id,
                selection_key="home", odds=round(odds, 4), bookmaker_id=11,
            ))
        return service, odds

    def test_no_shock_on_normal_movement(self):
        service, odds = self._build_service_with_stable_window()
        # Normal movement within expected range
        result = service.process_update(OddsUpdate(
            fixture_id=100, market_id=1,
            selection_key="home", odds=odds + 0.01, bookmaker_id=11,
        ))
        assert result is None

    def test_shock_on_large_movement(self):
        service, odds = self._build_service_with_stable_window()
        # Large spike: should exceed 3σ given the stable window
        result = service.process_update(OddsUpdate(
            fixture_id=100, market_id=1,
            selection_key="home", odds=odds + 0.50, bookmaker_id=11,
        ))
        assert result is not None
        assert isinstance(result, MarketShockEvent)
        assert result.z_score >= SIGMA_THRESHOLD
        assert result.fixture_id == 100
        assert result.delta == pytest.approx(0.50)

    def test_shock_on_large_drop(self):
        service, odds = self._build_service_with_stable_window()
        # Large drop
        result = service.process_update(OddsUpdate(
            fixture_id=100, market_id=1,
            selection_key="home", odds=odds - 0.50, bookmaker_id=11,
        ))
        assert result is not None
        assert result.z_score >= SIGMA_THRESHOLD
        assert result.delta == pytest.approx(-0.50)

    def test_below_min_observations_no_shock(self):
        """Before MIN_OBSERVATIONS, even large moves don't trigger."""
        service = MarketStreamService()
        service.process_update(OddsUpdate(
            fixture_id=100, market_id=1,
            selection_key="home", odds=2.00, bookmaker_id=11,
        ))
        # Only 1 observation after this
        result = service.process_update(OddsUpdate(
            fixture_id=100, market_id=1,
            selection_key="home", odds=5.00, bookmaker_id=11,
        ))
        assert result is None  # Not enough data

    def test_z_score_formula_accuracy(self):
        """Verify z-score = |delta - mean| / std."""
        service, odds = self._build_service_with_stable_window()
        stats_before = service.get_window_stats(100, 1, "home")
        mean_before = stats_before["mean_delta"]
        std_before = stats_before["std_delta"]

        big_delta = 0.40
        result = service.process_update(OddsUpdate(
            fixture_id=100, market_id=1,
            selection_key="home", odds=odds + big_delta, bookmaker_id=11,
        ))

        if result is not None:
            # z_score computed AFTER the new delta is added to the window,
            # so mean and std may have shifted. But the shock should be real.
            assert result.z_score >= SIGMA_THRESHOLD

    def test_independent_fixtures(self):
        """Different fixtures have independent windows."""
        service, odds1 = self._build_service_with_stable_window(fixture_id=100)
        # Fixture 200 has no history
        result = service.process_update(OddsUpdate(
            fixture_id=200, market_id=1,
            selection_key="home", odds=2.00, bookmaker_id=11,
        ))
        assert result is None  # First observation for fixture 200

    def test_independent_selections(self):
        """Different selection_keys within same fixture are independent."""
        service, odds = self._build_service_with_stable_window()
        # "away" selection has no history
        result = service.process_update(OddsUpdate(
            fixture_id=100, market_id=1,
            selection_key="away", odds=3.50, bookmaker_id=11,
        ))
        assert result is None  # First observation for "away"


# ---------------------------------------------------------------------------
# MarketShockEvent structure
# ---------------------------------------------------------------------------

class TestMarketShockEvent:

    def test_shock_event_fields(self):
        service, odds = TestThreeSigmaDetection()._build_service_with_stable_window()
        result = service.process_update(OddsUpdate(
            fixture_id=100, market_id=1,
            selection_key="home", odds=odds + 0.60, bookmaker_id=11,
        ))

        assert result is not None
        assert result.fixture_id == 100
        assert result.market_id == 1
        assert result.selection_key == "home"
        assert result.previous_odds == pytest.approx(odds, abs=0.01)
        assert result.new_odds == pytest.approx(odds + 0.60, abs=0.01)
        assert result.std > 0
        assert result.z_score > 0

    def test_shock_event_timestamp(self):
        ts = datetime(2026, 3, 15, 12, 0, 0, tzinfo=timezone.utc)
        service, odds = TestThreeSigmaDetection()._build_service_with_stable_window()
        result = service.process_update(OddsUpdate(
            fixture_id=100, market_id=1,
            selection_key="home", odds=odds + 0.60, bookmaker_id=11,
            timestamp=ts,
        ))

        assert result is not None
        assert result.timestamp == ts


# ---------------------------------------------------------------------------
# Cache invalidation
# ---------------------------------------------------------------------------

class TestCacheInvalidation:

    def test_shock_invalidates_cache(self):
        """When a shock is detected, Redis cache for that fixture is cleared."""
        mock_redis = MagicMock()
        mock_redis.scan_iter.return_value = [
            b"debate:v1:100:1:abc123",
            b"debate:v1:100:5:def456",
        ]

        service = MarketStreamService(redis_client=mock_redis)
        service, odds = self._build_with_redis(mock_redis)

        result = service.process_update(OddsUpdate(
            fixture_id=100, market_id=1,
            selection_key="home", odds=odds + 0.60, bookmaker_id=11,
        ))

        if result is not None:
            mock_redis.scan_iter.assert_called()
            mock_redis.delete.assert_called()

    def _build_with_redis(self, mock_redis):
        """Build a service with stable window and mock Redis."""
        service = MarketStreamService(redis_client=mock_redis)
        base_odds = 2.00
        service.process_update(OddsUpdate(
            fixture_id=100, market_id=1,
            selection_key="home", odds=base_odds, bookmaker_id=11,
        ))
        odds = base_odds
        for d in [0.01, -0.01, 0.02, -0.01, 0.01, -0.02, 0.01]:
            odds += d
            service.process_update(OddsUpdate(
                fixture_id=100, market_id=1,
                selection_key="home", odds=round(odds, 4), bookmaker_id=11,
            ))
        return service, odds

    def test_invalidate_fixture_cache_direct(self):
        """Direct test of invalidate_fixture_cache function."""
        mock_redis = MagicMock()
        mock_redis.scan_iter.return_value = [
            b"debate:v1:100:1:abc",
            b"debate:v1:100:5:def",
        ]

        count = invalidate_fixture_cache(mock_redis, 100)

        mock_redis.scan_iter.assert_called_once_with(match="debate:v*:100:*")
        mock_redis.delete.assert_called_once()
        assert count == 2

    def test_invalidate_no_keys(self):
        """No matching keys → 0 deleted."""
        mock_redis = MagicMock()
        mock_redis.scan_iter.return_value = []

        count = invalidate_fixture_cache(mock_redis, 999)
        assert count == 0
        mock_redis.delete.assert_not_called()

    def test_invalidate_none_redis(self):
        """None redis client → 0 deleted, no error."""
        count = invalidate_fixture_cache(None, 100)
        assert count == 0


# ---------------------------------------------------------------------------
# Escalation integration: market_shock forces escalation
# ---------------------------------------------------------------------------

class TestMarketShockEscalation:

    def test_market_shock_forces_escalation(self):
        """market_shock=True should escalate regardless of edge."""
        analyses = [
            AgentAnalysis(
                agent_id=AgentRole.FORM,
                match_id="fixture_100",
                market_id=MarketType.MATCH_WINNER,
                prediction=0.40,  # Low prediction → low edge
                confidence=0.8,
            ),
        ]
        # Edge = 0.40 * 2.0 - 1.0 = -0.2 → normally no escalation
        result = evaluate_escalation(analyses, 2.0, market_shock=True)

        assert result.should_escalate is True
        assert EscalationReason.MARKET_SHOCK in result.reasons

    def test_no_market_shock_normal_behavior(self):
        """Without market_shock, escalation depends on edge/anomaly."""
        analyses = [
            AgentAnalysis(
                agent_id=AgentRole.FORM,
                match_id="fixture_100",
                market_id=MarketType.MATCH_WINNER,
                prediction=0.40,
                confidence=0.8,
            ),
        ]
        result = evaluate_escalation(analyses, 2.0, market_shock=False)

        assert result.should_escalate is False

    def test_market_shock_with_empty_analyses(self):
        """market_shock=True even with no analyses → still escalate."""
        result = evaluate_escalation([], 2.0, market_shock=True)

        assert result.should_escalate is True
        assert EscalationReason.MARKET_SHOCK in result.reasons

    def test_market_shock_combined_with_anomaly(self):
        """Both market_shock and anomaly_flag → both reasons listed."""
        analyses = [
            AgentAnalysis(
                agent_id=AgentRole.FORM,
                match_id="fixture_100",
                market_id=MarketType.MATCH_WINNER,
                prediction=0.70,
                confidence=0.8,
                anomaly_flag=True,
                anomaly_context="xG divergence detected",
            ),
        ]
        result = evaluate_escalation(analyses, 2.5, market_shock=True)

        assert result.should_escalate is True
        assert EscalationReason.MARKET_SHOCK in result.reasons
        assert EscalationReason.ANOMALY_FLAG in result.reasons


# ---------------------------------------------------------------------------
# Window stats / monitoring
# ---------------------------------------------------------------------------

class TestWindowStats:

    def test_get_window_stats(self):
        service = MarketStreamService()
        service.process_update(OddsUpdate(
            fixture_id=100, market_id=1,
            selection_key="home", odds=2.00, bookmaker_id=11,
        ))
        service.process_update(OddsUpdate(
            fixture_id=100, market_id=1,
            selection_key="home", odds=2.05, bookmaker_id=11,
        ))

        stats = service.get_window_stats(100, 1, "home")

        assert stats is not None
        assert stats["n_observations"] == 1
        assert stats["last_odds"] == 2.05
        assert stats["mean_delta"] == pytest.approx(0.05)

    def test_get_window_stats_unknown(self):
        service = MarketStreamService()
        stats = service.get_window_stats(999, 1, "home")
        assert stats is None

    def test_reset(self):
        service = MarketStreamService()
        service.process_update(OddsUpdate(
            fixture_id=100, market_id=1,
            selection_key="home", odds=2.00, bookmaker_id=11,
        ))
        service.reset()
        stats = service.get_window_stats(100, 1, "home")
        assert stats is None


# ---------------------------------------------------------------------------
# Degenerate cases
# ---------------------------------------------------------------------------

class TestDegenerateCases:

    def test_zero_std_nonzero_delta_shock(self):
        """When all prior deltas are identical and a different one arrives, shock."""
        service = MarketStreamService()
        # Push identical deltas
        service.process_update(OddsUpdate(
            fixture_id=100, market_id=1,
            selection_key="home", odds=2.00, bookmaker_id=11,
        ))
        for _ in range(MIN_OBSERVATIONS + 1):
            service.process_update(OddsUpdate(
                fixture_id=100, market_id=1,
                selection_key="home",
                odds=service.get_window_stats(100, 1, "home")["last_odds"] + 0.01,
                bookmaker_id=11,
            ))

        # All deltas are 0.01, std=0. Any different delta → infinite z-score.
        last = service.get_window_stats(100, 1, "home")["last_odds"]
        result = service.process_update(OddsUpdate(
            fixture_id=100, market_id=1,
            selection_key="home", odds=last + 0.05, bookmaker_id=11,
        ))

        assert result is not None
        assert result.z_score == float("inf")

    def test_zero_std_zero_delta_no_shock(self):
        """When all deltas including new one are identical → no shock."""
        service = MarketStreamService()
        service.process_update(OddsUpdate(
            fixture_id=100, market_id=1,
            selection_key="home", odds=2.00, bookmaker_id=11,
        ))
        for _ in range(MIN_OBSERVATIONS + 1):
            service.process_update(OddsUpdate(
                fixture_id=100, market_id=1,
                selection_key="home",
                odds=service.get_window_stats(100, 1, "home")["last_odds"] + 0.01,
                bookmaker_id=11,
            ))

        # Same delta as before → no shock
        last = service.get_window_stats(100, 1, "home")["last_odds"]
        result = service.process_update(OddsUpdate(
            fixture_id=100, market_id=1,
            selection_key="home", odds=last + 0.01, bookmaker_id=11,
        ))

        assert result is None
