# tests/test_agents_consensus_unit.py
"""Unit tests for the ConsensusEngine.

Validates: multiplicative weighting, Kelly ≤ 5%, zero-weight abort,
disagreement abort, impact_matrix generation, and single-agent safety.
"""
from backend.agents.consensus import (
    AGREEMENT_THRESHOLD,
    BETA,
    DELTA,
    GAMMA,
    KELLY_DIVISOR,
    MAX_DISAGREEMENT,
    MAX_KELLY,
    _compute_agreement_bonus,
    _compute_weight,
    _kelly_fraction,
    build_consensus,
)
from backend.agents.schemas import (
    AgentAnalysis,
    AgentRole,
    AgentTrackRecord,
    CalibratedAnalysis,
    ConsensusResult,
    MarketType,
    NoBetSignal,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _analysis(
    role: AgentRole = AgentRole.FORM,
    prediction: float = 0.55,
    confidence: float = 0.8,
    match_id: str = "fixture_100",
    market_id: MarketType = MarketType.MATCH_WINNER,
) -> AgentAnalysis:
    return AgentAnalysis(
        agent_id=role,
        match_id=match_id,
        market_id=market_id,
        prediction=prediction,
        confidence=confidence,
    )


def _track(
    role: AgentRole = AgentRole.FORM,
    league_id: int = 78,
    ema_ev_brier: float = 0.22,
) -> AgentTrackRecord:
    return AgentTrackRecord(
        agent_id=role,
        league_id=league_id,
        ema_ev_brier=ema_ev_brier,
    )


def _calibrated(
    analysis: AgentAnalysis,
    calibrated_prediction: float = 0.57,
) -> CalibratedAnalysis:
    shift = round(calibrated_prediction - analysis.prediction, 10)
    return CalibratedAnalysis(
        original=analysis,
        calibrated_prediction=calibrated_prediction,
        shift=shift,
    )


# ---------------------------------------------------------------------------
# Weight formula tests
# ---------------------------------------------------------------------------

class TestWeightFormula:

    def test_weight_basic(self):
        """W = track_score * (beta * confidence + gamma * agreement_bonus)."""
        w = _compute_weight(track_score_ev=0.22, confidence=0.8, agreement_bonus=1.0)
        expected = 0.22 * (BETA * 0.8 + GAMMA * 1.0)
        assert abs(w - expected) < 1e-9

    def test_weight_zero_track_score(self):
        """Zero track score ⟹ zero weight regardless of confidence."""
        w = _compute_weight(track_score_ev=0.0, confidence=1.0, agreement_bonus=1.3)
        assert w == 0.0

    def test_weight_increases_with_confidence(self):
        w_low = _compute_weight(0.22, confidence=0.3, agreement_bonus=1.0)
        w_high = _compute_weight(0.22, confidence=0.9, agreement_bonus=1.0)
        assert w_high > w_low

    def test_weight_increases_with_agreement(self):
        w_low = _compute_weight(0.22, confidence=0.7, agreement_bonus=1.0)
        w_high = _compute_weight(0.22, confidence=0.7, agreement_bonus=1.3)
        assert w_high > w_low


class TestAgreementBonus:

    def test_single_agent(self):
        """With n=1, no peers, bonus = 1.0."""
        bonus = _compute_agreement_bonus(0.55, [0.55])
        assert bonus == 1.0

    def test_all_agree(self):
        """All agents within threshold ⟹ maximum bonus."""
        preds = [0.55, 0.54, 0.56]
        bonus = _compute_agreement_bonus(0.55, preds, threshold=0.05)
        # agreeing_peers = 2, denominator = 2
        expected = 1.0 + DELTA * (2 / 2)
        assert abs(bonus - expected) < 1e-9

    def test_none_agree(self):
        """No agent within threshold ⟹ bonus = 1.0."""
        preds = [0.55, 0.20, 0.80]
        bonus = _compute_agreement_bonus(0.55, preds, threshold=0.01)
        assert bonus == 1.0

    def test_partial_agreement(self):
        """Only some agents agree."""
        preds = [0.55, 0.54, 0.30]
        bonus = _compute_agreement_bonus(0.55, preds, threshold=0.05)
        # agreeing_peers = 1 (0.54), denominator = 2
        expected = 1.0 + DELTA * (1 / 2)
        assert abs(bonus - expected) < 1e-9


# ---------------------------------------------------------------------------
# Kelly fraction tests
# ---------------------------------------------------------------------------

class TestKellyFraction:

    def test_positive_edge(self):
        """Positive EV ⟹ non-zero Kelly."""
        k = _kelly_fraction(consensus_prob=0.60, decimal_odds=2.0)
        # b=1.0, raw = (1*0.6 - 0.4)/1 = 0.2, fraction = 0.2 * 0.25 = 0.05
        assert abs(k - MAX_KELLY) < 1e-9

    def test_negative_edge(self):
        """Negative EV ⟹ Kelly = 0."""
        k = _kelly_fraction(consensus_prob=0.30, decimal_odds=2.0)
        assert k == 0.0

    def test_hard_cap_enforced(self):
        """Even with extreme edge, Kelly never exceeds 5%."""
        k = _kelly_fraction(consensus_prob=0.95, decimal_odds=5.0)
        assert k <= MAX_KELLY

    def test_edge_at_zero(self):
        """Exactly break-even ⟹ Kelly = 0."""
        # p=0.5, odds=2.0 ⟹ b=1, raw=(1*0.5-0.5)/1=0
        k = _kelly_fraction(consensus_prob=0.50, decimal_odds=2.0)
        assert k == 0.0

    def test_quarter_kelly(self):
        """Verify 1/4 divisor is applied."""
        # p=0.7, odds=2.0 ⟹ b=1, raw=(0.7-0.3)/1=0.4, 1/4 = 0.1 → capped at 0.05
        k = _kelly_fraction(consensus_prob=0.70, decimal_odds=2.0)
        assert k == MAX_KELLY

        # p=0.55, odds=2.0 ⟹ raw=0.1, 1/4=0.025
        k2 = _kelly_fraction(consensus_prob=0.55, decimal_odds=2.0)
        expected = 0.1 * KELLY_DIVISOR
        assert abs(k2 - expected) < 1e-9

    def test_invalid_odds(self):
        """Odds ≤ 1.0 ⟹ Kelly = 0 (no profit possible)."""
        k = _kelly_fraction(consensus_prob=0.90, decimal_odds=1.0)
        assert k == 0.0


# ---------------------------------------------------------------------------
# build_consensus — abort conditions
# ---------------------------------------------------------------------------

class TestConsensusAbort:

    def test_zero_weight_aborts(self):
        """All agents with track_score=0 ⟹ NoBetSignal."""
        analyses = [
            _analysis(AgentRole.FORM, prediction=0.55),
            _analysis(AgentRole.TACTICAL, prediction=0.60),
        ]
        tracks = {
            AgentRole.FORM: _track(AgentRole.FORM, ema_ev_brier=0.0),
            AgentRole.TACTICAL: _track(AgentRole.TACTICAL, ema_ev_brier=0.0),
        }
        result = build_consensus(
            analyses, tracks, "fixture_100", MarketType.MATCH_WINNER, 2.0
        )
        assert isinstance(result, NoBetSignal)
        assert result.reason == "All agents below minimum track score threshold"
        assert "FormAgent" in result.agent_predictions
        assert "TacticalAgent" in result.agent_predictions

    def test_empty_analyses_aborts(self):
        """No analyses ⟹ NoBetSignal."""
        result = build_consensus(
            [], {}, "fixture_100", MarketType.MATCH_WINNER, 2.0
        )
        assert isinstance(result, NoBetSignal)
        assert "No agent" in result.reason

    def test_high_disagreement_aborts(self):
        """Spread > 0.25 among qualified agents ⟹ NoBetSignal."""
        analyses = [
            _analysis(AgentRole.FORM, prediction=0.70),
            _analysis(AgentRole.TACTICAL, prediction=0.40),
        ]
        tracks = {
            AgentRole.FORM: _track(AgentRole.FORM, ema_ev_brier=0.30),
            AgentRole.TACTICAL: _track(AgentRole.TACTICAL, ema_ev_brier=0.30),
        }
        result = build_consensus(
            analyses, tracks, "fixture_100", MarketType.MATCH_WINNER, 2.0
        )
        assert isinstance(result, NoBetSignal)
        assert result.reason == "High weighted disagreement"

    def test_disagreement_below_threshold_passes(self):
        """Spread ≤ 0.25 ⟹ no abort."""
        analyses = [
            _analysis(AgentRole.FORM, prediction=0.55),
            _analysis(AgentRole.TACTICAL, prediction=0.50),
        ]
        tracks = {
            AgentRole.FORM: _track(AgentRole.FORM, ema_ev_brier=0.30),
            AgentRole.TACTICAL: _track(AgentRole.TACTICAL, ema_ev_brier=0.30),
        }
        result = build_consensus(
            analyses, tracks, "fixture_100", MarketType.MATCH_WINNER, 2.5
        )
        assert isinstance(result, ConsensusResult)

    def test_disagreement_ignores_low_track_agents(self):
        """Agents below DISAGREEMENT_TRACK_FLOOR are excluded from spread check."""
        analyses = [
            _analysis(AgentRole.FORM, prediction=0.70),
            _analysis(AgentRole.TACTICAL, prediction=0.30),  # wild prediction
        ]
        tracks = {
            AgentRole.FORM: _track(AgentRole.FORM, ema_ev_brier=0.30),
            AgentRole.TACTICAL: _track(AgentRole.TACTICAL, ema_ev_brier=0.10),  # below 0.2
        }
        result = build_consensus(
            analyses, tracks, "fixture_100", MarketType.MATCH_WINNER, 2.0
        )
        # Only 1 qualified agent (FORM) ⟹ spread check skipped, no abort
        assert isinstance(result, ConsensusResult)


# ---------------------------------------------------------------------------
# build_consensus — normal operation
# ---------------------------------------------------------------------------

class TestConsensusNormal:

    def test_single_agent_safe(self):
        """n=1 must not crash and should produce a valid result."""
        analyses = [_analysis(AgentRole.FORM, prediction=0.60, confidence=0.9)]
        tracks = {AgentRole.FORM: _track(AgentRole.FORM, ema_ev_brier=0.22)}
        result = build_consensus(
            analyses, tracks, "fixture_100", MarketType.MATCH_WINNER, 2.5
        )
        assert isinstance(result, ConsensusResult)
        assert result.consensus_probability == 0.60
        assert AgentRole.FORM in result.participating_agents

    def test_consensus_probability_is_weighted_average(self):
        """Consensus prob = Σ(w_i * p_i) / Σ(w_i)."""
        analyses = [
            _analysis(AgentRole.FORM, prediction=0.50, confidence=0.8),
            _analysis(AgentRole.MARKET, prediction=0.70, confidence=0.8),
        ]
        tracks = {
            AgentRole.FORM: _track(AgentRole.FORM, ema_ev_brier=0.10),
            AgentRole.MARKET: _track(AgentRole.MARKET, ema_ev_brier=0.30),
        }
        result = build_consensus(
            analyses, tracks, "fixture_100", MarketType.MATCH_WINNER, 2.5
        )
        assert isinstance(result, ConsensusResult)
        # Higher track score agent (MARKET, 0.30) should pull consensus toward 0.70
        assert result.consensus_probability > 0.60

    def test_impact_matrix_generated(self):
        """Impact matrix must contain all participating agents."""
        analyses = [
            _analysis(AgentRole.FORM, prediction=0.55),
            _analysis(AgentRole.TACTICAL, prediction=0.60),
            _analysis(AgentRole.MARKET, prediction=0.50),
        ]
        tracks = {
            role: _track(role, ema_ev_brier=0.22)
            for role in [AgentRole.FORM, AgentRole.TACTICAL, AgentRole.MARKET]
        }
        result = build_consensus(
            analyses, tracks, "fixture_100", MarketType.MATCH_WINNER, 2.5
        )
        assert isinstance(result, ConsensusResult)
        assert "FormAgent" in result.impact_matrix
        assert "TacticalAgent" in result.impact_matrix
        assert "MarketAgent" in result.impact_matrix

    def test_impact_matrix_sums_near_zero(self):
        """Impact contributions should approximately sum to zero (redistributive)."""
        analyses = [
            _analysis(AgentRole.FORM, prediction=0.40),
            _analysis(AgentRole.TACTICAL, prediction=0.60),
            _analysis(AgentRole.MARKET, prediction=0.55),
            _analysis(AgentRole.HISTORICAL, prediction=0.45),
        ]
        tracks = {
            role: _track(role, ema_ev_brier=0.22)
            for role in [AgentRole.FORM, AgentRole.TACTICAL, AgentRole.MARKET, AgentRole.HISTORICAL]
        }
        result = build_consensus(
            analyses, tracks, "fixture_100", MarketType.MATCH_WINNER, 2.5
        )
        assert isinstance(result, ConsensusResult)
        total_impact = sum(result.impact_matrix.values())
        assert abs(total_impact) < 1e-4

    def test_kelly_in_result_respects_cap(self):
        """Kelly fraction in ConsensusResult never exceeds 5%."""
        analyses = [_analysis(AgentRole.FORM, prediction=0.90, confidence=1.0)]
        tracks = {AgentRole.FORM: _track(AgentRole.FORM, ema_ev_brier=0.50)}
        result = build_consensus(
            analyses, tracks, "fixture_100", MarketType.MATCH_WINNER, 5.0
        )
        assert isinstance(result, ConsensusResult)
        assert result.kelly_fraction <= MAX_KELLY

    def test_negative_edge_no_bet(self):
        """Low probability with even odds ⟹ is_bet_recommended=False."""
        analyses = [_analysis(AgentRole.FORM, prediction=0.30, confidence=0.9)]
        tracks = {AgentRole.FORM: _track(AgentRole.FORM, ema_ev_brier=0.22)}
        result = build_consensus(
            analyses, tracks, "fixture_100", MarketType.MATCH_WINNER, 2.0
        )
        assert isinstance(result, ConsensusResult)
        assert result.is_bet_recommended is False
        assert result.kelly_fraction == 0.0

    def test_missing_track_record_uses_zero(self):
        """Agent without track record gets weight=0 (no track score)."""
        analyses = [
            _analysis(AgentRole.FORM, prediction=0.55),
            _analysis(AgentRole.TACTICAL, prediction=0.60),
        ]
        # Only FORM has a track record; TACTICAL defaults to 0
        tracks = {AgentRole.FORM: _track(AgentRole.FORM, ema_ev_brier=0.22)}
        result = build_consensus(
            analyses, tracks, "fixture_100", MarketType.MATCH_WINNER, 2.5
        )
        assert isinstance(result, ConsensusResult)
        # Consensus should be pulled entirely toward FORM's prediction
        assert result.consensus_probability == 0.55


# ---------------------------------------------------------------------------
# Calibrated input
# ---------------------------------------------------------------------------

class TestCalibratedInput:

    def test_uses_calibrated_prediction(self):
        """When CalibratedAnalysis is provided, use calibrated_prediction."""
        raw = _analysis(AgentRole.FORM, prediction=0.50, confidence=0.8)
        cal = _calibrated(raw, calibrated_prediction=0.58)
        tracks = {AgentRole.FORM: _track(AgentRole.FORM, ema_ev_brier=0.22)}
        result = build_consensus(
            [cal], tracks, "fixture_100", MarketType.MATCH_WINNER, 2.5
        )
        assert isinstance(result, ConsensusResult)
        assert result.consensus_probability == 0.58

    def test_mixed_raw_and_calibrated(self):
        """Engine handles a mix of AgentAnalysis and CalibratedAnalysis."""
        raw = _analysis(AgentRole.TACTICAL, prediction=0.55, confidence=0.8)
        cal_base = _analysis(AgentRole.FORM, prediction=0.50, confidence=0.8)
        cal = _calibrated(cal_base, calibrated_prediction=0.60)
        tracks = {
            AgentRole.FORM: _track(AgentRole.FORM, ema_ev_brier=0.22),
            AgentRole.TACTICAL: _track(AgentRole.TACTICAL, ema_ev_brier=0.22),
        }
        result = build_consensus(
            [cal, raw], tracks, "fixture_100", MarketType.MATCH_WINNER, 2.5
        )
        assert isinstance(result, ConsensusResult)
        # Both agents equal weight, preds 0.60 and 0.55 → consensus ≈ 0.575
        assert 0.55 < result.consensus_probability < 0.60


# ---------------------------------------------------------------------------
# Market type coverage
# ---------------------------------------------------------------------------

class TestMarketTypes:

    def test_over_under(self):
        analyses = [_analysis(AgentRole.FORM, prediction=0.65, market_id=MarketType.OVER_UNDER_25)]
        tracks = {AgentRole.FORM: _track(AgentRole.FORM, ema_ev_brier=0.22)}
        result = build_consensus(
            analyses, tracks, "fixture_100", MarketType.OVER_UNDER_25, 1.90
        )
        assert isinstance(result, ConsensusResult)
        assert result.market_id == MarketType.OVER_UNDER_25

    def test_btts(self):
        analyses = [_analysis(AgentRole.FORM, prediction=0.55, market_id=MarketType.BTTS)]
        tracks = {AgentRole.FORM: _track(AgentRole.FORM, ema_ev_brier=0.22)}
        result = build_consensus(
            analyses, tracks, "fixture_100", MarketType.BTTS, 2.10
        )
        assert isinstance(result, ConsensusResult)
        assert result.market_id == MarketType.BTTS
