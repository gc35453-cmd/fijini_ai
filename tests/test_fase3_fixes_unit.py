"""Unit tests for Fase 3 fixes (P2 robustness + P1 logging).

Tests:
- P2-1: Recalibrator output clamped to [1e-9, 1.0]
- P2-2: Power devig k<=0 falls back to proportional
- P2-3: is_bet uses epsilon threshold
- P1-5: Settlement debug logging for skipped bets
"""
import math
import sys
from pathlib import Path
from unittest.mock import MagicMock

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


# ---------------------------------------------------------------------------
# P2-1: Recalibrator output clamped
# ---------------------------------------------------------------------------
from backend.services.value_report_service import _try_apply_recalibrator  # noqa: E402


def test_recalibrator_clamps_negative_output(tmp_path: Path, monkeypatch) -> None:
    """Calibrator outputting negative values should be clamped to 1e-9."""
    import joblib
    from sklearn.isotonic import IsotonicRegression

    # Fit an IsotonicRegression that can produce out-of-range values via extrapolation.
    # By setting out_of_bounds="clip" with y_min < 0, we can get negative predictions.
    ir = IsotonicRegression(out_of_bounds="clip", y_min=-0.2, y_max=1.2)
    ir.fit(np.array([0.1, 0.3, 0.5, 0.7, 0.9]),
           np.array([-0.1, 0.2, 0.5, 0.8, 1.1]))

    artifact_dir = str(tmp_path / "artifacts")
    (tmp_path / "artifacts").mkdir()
    joblib.dump(ir, f"{artifact_dir}/recalibrator_league_78_market_1.joblib")

    monkeypatch.setenv("PAPERTRADE_B3_ARTIFACT_DIR", artifact_dir)

    # Clear caches
    from backend.services import value_report_service
    value_report_service._RECALIBRATOR_CACHE.clear()
    value_report_service._RECALIBRATOR_MISSING.clear()

    # Use a low input (0.10) that maps to -0.1 before clamping
    result = _try_apply_recalibrator(
        {"home": 0.10, "draw": 0.50, "away": 0.40},
        market_id=1, league_id=78,
    )
    # All values should be > 0 and sum to ~1.0
    assert all(v > 0 for v in result.values()), f"Got non-positive prob: {result}"
    assert abs(sum(result.values()) - 1.0) < 1e-6, f"Probs don't sum to 1: {result}"

    # Clean up
    value_report_service._RECALIBRATOR_CACHE.clear()
    value_report_service._RECALIBRATOR_MISSING.clear()


# ---------------------------------------------------------------------------
# P2-2: Power devig k<=0 falls back to proportional
# ---------------------------------------------------------------------------
from backend.devig import power_devig, proportional_devig  # noqa: E402


def test_power_devig_normal_case() -> None:
    """Normal overround converges and sums to 1."""
    implied = {"home": 0.40, "draw": 0.30, "away": 0.38}  # overround=1.08
    fair = power_devig(implied)
    assert abs(sum(fair.values()) - 1.0) < 1e-6
    assert all(0 < v < 1 for v in fair.values())


def test_power_devig_no_margin() -> None:
    """Overround <= 1 should just normalize."""
    implied = {"home": 0.40, "draw": 0.30, "away": 0.30}  # sum=1.0
    fair = power_devig(implied)
    assert abs(sum(fair.values()) - 1.0) < 1e-6


def test_power_devig_negative_prob_falls_back() -> None:
    """Negative implied prob falls back to proportional."""
    implied = {"home": -0.1, "draw": 0.60, "away": 0.60}
    fair = power_devig(implied)
    expected = proportional_devig(implied)
    assert fair == expected


def test_power_devig_empty() -> None:
    """Empty input returns empty."""
    assert power_devig({}) == {}


# ---------------------------------------------------------------------------
# P2-3: is_bet epsilon threshold
# ---------------------------------------------------------------------------
from backend.agents.consensus import build_consensus  # noqa: E402
from backend.agents.schemas import (  # noqa: E402
    AgentAnalysis,
    AgentRole,
    AgentTrackRecord,
    ConsensusResult,
    MarketType,
)


def test_marginal_edge_not_recommended() -> None:
    """Edge of 1e-15 (floating-point noise) should NOT trigger a bet."""
    # Create analysis where consensus_prob * odds ≈ 1.0 (edge ≈ 0)
    analyses = [
        AgentAnalysis(
            agent_id=AgentRole.FORM,
            match_id="test_1",
            market_id=MarketType.MATCH_WINNER,
            prediction=0.50,  # p=0.50, odds=2.0 → edge=0
            confidence=0.8,
            reasoning="test",
        ),
    ]
    track_records = {
        AgentRole.FORM: AgentTrackRecord(
            agent_id=AgentRole.FORM, league_id=78, ema_ev_brier=0.5,
        ),
    }
    result = build_consensus(
        analyses, track_records,
        match_id="test_1", market_id=MarketType.MATCH_WINNER, decimal_odds=2.0,
    )
    assert isinstance(result, ConsensusResult)
    assert result.is_bet_recommended is False, (
        f"Edge={result.consensus_probability * 2.0 - 1} should not trigger bet"
    )


# ---------------------------------------------------------------------------
# P1-5: Settlement logging (structural — verify log.debug calls exist)
# ---------------------------------------------------------------------------


def test_settlement_logging_exists() -> None:
    """Verify that settlement skip paths include debug logging."""
    import inspect
    from scripts.papertrade_value_signals import settle_pending_bets

    source = inspect.getsource(settle_pending_bets)
    # Check that debug logging exists for skip paths
    assert "log.debug" in source, "settle_pending_bets should have debug logging for skipped bets"
    assert "missing data" in source or "missing goals" in source, (
        "Settlement should log reason for skipped bets"
    )
