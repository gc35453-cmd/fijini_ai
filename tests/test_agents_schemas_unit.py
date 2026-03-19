# tests/test_agents_schemas_unit.py
"""Unit tests for Multi-Agent Deliberative System data contracts.

Validates: probability ranges (0-1), strict typing, impact_matrix keys,
invariant enforcement, and cross-field consistency.
"""
from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from backend.agents.schemas import (
    AgentAnalysis,
    AgentRole,
    AgentTrackRecord,
    CalibratedAnalysis,
    ConsensusResult,
    ContextInsight,
    DebateSession,
    EscalationDecision,
    EscalationReason,
    MarketType,
    NoBetSignal,
)


# ---------------------------------------------------------------------------
# AgentAnalysis
# ---------------------------------------------------------------------------

class TestAgentAnalysis:

    def _valid(self, **overrides):
        defaults = dict(
            agent_id=AgentRole.FORM,
            match_id="fixture_12345",
            market_id=MarketType.MATCH_WINNER,
            prediction=0.45,
            confidence=0.8,
        )
        defaults.update(overrides)
        return AgentAnalysis(**defaults)

    def test_valid_creation(self):
        a = self._valid()
        assert a.agent_id == AgentRole.FORM
        assert a.prediction == 0.45
        assert a.confidence == 0.8
        assert a.anomaly_flag is False
        assert a.anomaly_context is None
        assert isinstance(a.timestamp, datetime)

    def test_prediction_range_low(self):
        with pytest.raises(ValidationError, match="prediction"):
            self._valid(prediction=-0.01)

    def test_prediction_range_high(self):
        with pytest.raises(ValidationError, match="prediction"):
            self._valid(prediction=1.01)

    def test_confidence_range_low(self):
        with pytest.raises(ValidationError, match="confidence"):
            self._valid(confidence=-0.1)

    def test_confidence_range_high(self):
        with pytest.raises(ValidationError, match="confidence"):
            self._valid(confidence=1.5)

    def test_boundary_values(self):
        a = self._valid(prediction=0.0, confidence=1.0)
        assert a.prediction == 0.0
        assert a.confidence == 1.0

    def test_anomaly_context_without_flag_rejected(self):
        with pytest.raises(ValidationError, match="anomaly_context"):
            self._valid(anomaly_flag=False, anomaly_context="something odd")

    def test_anomaly_context_with_flag_accepted(self):
        a = self._valid(anomaly_flag=True, anomaly_context="line moved 15%")
        assert a.anomaly_context == "line moved 15%"

    def test_anomaly_flag_without_context_accepted(self):
        a = self._valid(anomaly_flag=True)
        assert a.anomaly_flag is True
        assert a.anomaly_context is None

    def test_all_agent_roles(self):
        for role in AgentRole:
            a = self._valid(agent_id=role)
            assert a.agent_id == role

    def test_all_market_types(self):
        for market in MarketType:
            a = self._valid(market_id=market)
            assert a.market_id == market

    def test_metadata_default_empty(self):
        a = self._valid()
        assert a.metadata == {}

    def test_metadata_custom(self):
        a = self._valid(metadata={"feature_importance": [0.3, 0.7]})
        assert "feature_importance" in a.metadata


# ---------------------------------------------------------------------------
# CalibratedAnalysis
# ---------------------------------------------------------------------------

class TestCalibratedAnalysis:

    def _original(self, prediction=0.45):
        return AgentAnalysis(
            agent_id=AgentRole.FORM,
            match_id="fixture_12345",
            market_id=MarketType.MATCH_WINNER,
            prediction=prediction,
            confidence=0.8,
        )

    def test_valid_calibration(self):
        orig = self._original(prediction=0.45)
        cal = CalibratedAnalysis(
            original=orig,
            calibrated_prediction=0.50,
            shift=0.05,
        )
        assert cal.calibrated_prediction == 0.50
        assert cal.shift == 0.05

    def test_shift_mismatch_rejected(self):
        orig = self._original(prediction=0.45)
        with pytest.raises(ValidationError, match="shift"):
            CalibratedAnalysis(
                original=orig,
                calibrated_prediction=0.50,
                shift=0.10,
            )

    def test_calibrated_prediction_range(self):
        orig = self._original(prediction=0.45)
        with pytest.raises(ValidationError, match="calibrated_prediction"):
            CalibratedAnalysis(
                original=orig,
                calibrated_prediction=1.5,
                shift=1.05,
            )

    def test_negative_shift(self):
        orig = self._original(prediction=0.60)
        cal = CalibratedAnalysis(
            original=orig,
            calibrated_prediction=0.55,
            shift=-0.05,
        )
        assert cal.shift == -0.05


# ---------------------------------------------------------------------------
# EscalationDecision
# ---------------------------------------------------------------------------

class TestEscalationDecision:

    def test_valid_escalation(self):
        e = EscalationDecision(
            should_escalate=True,
            reasons=[EscalationReason.HIGH_EDGE],
            pre_consensus_probability=0.65,
            interim_edge=0.12,
        )
        assert e.should_escalate is True

    def test_escalation_without_reasons_rejected(self):
        with pytest.raises(ValidationError, match="reason"):
            EscalationDecision(
                should_escalate=True,
                reasons=[],
                pre_consensus_probability=0.65,
                interim_edge=0.12,
            )

    def test_no_escalation_no_reasons_ok(self):
        e = EscalationDecision(
            should_escalate=False,
            pre_consensus_probability=0.40,
            interim_edge=0.02,
        )
        assert e.reasons == []

    def test_multiple_reasons(self):
        e = EscalationDecision(
            should_escalate=True,
            reasons=[EscalationReason.HIGH_EDGE, EscalationReason.ANOMALY_FLAG],
            pre_consensus_probability=0.70,
            interim_edge=0.15,
        )
        assert len(e.reasons) == 2


# ---------------------------------------------------------------------------
# ContextInsight
# ---------------------------------------------------------------------------

class TestContextInsight:

    def test_valid_insight(self):
        c = ContextInsight(
            match_id="fixture_12345",
            rationale="Key striker confirmed out with injury per official lineup release",
            probability_adjustment=-0.08,
            tools_used=["get_official_lineups"],
            confidence=0.75,
        )
        assert c.probability_adjustment == -0.08

    def test_rationale_too_short_rejected(self):
        with pytest.raises(ValidationError, match="rationale"):
            ContextInsight(
                match_id="fixture_12345",
                rationale="short",
                probability_adjustment=0.0,
                confidence=0.5,
            )

    def test_adjustment_range(self):
        with pytest.raises(ValidationError, match="probability_adjustment"):
            ContextInsight(
                match_id="fixture_12345",
                rationale="Extreme adjustment test for boundaries",
                probability_adjustment=0.6,
                confidence=0.5,
            )


# ---------------------------------------------------------------------------
# ConsensusResult & impact_matrix
# ---------------------------------------------------------------------------

class TestConsensusResult:

    def _valid(self, **overrides):
        defaults = dict(
            match_id="fixture_12345",
            market_id=MarketType.MATCH_WINNER,
            consensus_probability=0.55,
            is_bet_recommended=True,
            kelly_fraction=0.02,
            rationale="Positive edge detected across agents",
            impact_matrix={
                "FormAgent": -0.03,
                "TacticalAgent": 0.05,
                "MarketAgent": 0.02,
                "HistoricalAgent": -0.01,
            },
            participating_agents=[
                AgentRole.FORM,
                AgentRole.TACTICAL,
                AgentRole.MARKET,
                AgentRole.HISTORICAL,
            ],
        )
        defaults.update(overrides)
        return ConsensusResult(**defaults)

    def test_valid_consensus(self):
        c = self._valid()
        assert c.consensus_probability == 0.55
        assert c.kelly_fraction == 0.02
        assert c.is_bet_recommended is True
        assert len(c.impact_matrix) == 4

    def test_kelly_cap_at_5_percent(self):
        with pytest.raises(ValidationError, match="kelly_fraction"):
            self._valid(kelly_fraction=0.06)

    def test_kelly_non_negative(self):
        with pytest.raises(ValidationError, match="kelly_fraction"):
            self._valid(kelly_fraction=-0.01)

    def test_kelly_at_boundary(self):
        c = self._valid(kelly_fraction=0.05)
        assert c.kelly_fraction == 0.05

    def test_invalid_agent_in_impact_matrix(self):
        with pytest.raises(ValidationError, match="Unknown agent"):
            self._valid(impact_matrix={"InvalidAgent": 0.05})

    def test_all_valid_agents_in_impact_matrix(self):
        matrix = {role.value: 0.01 for role in AgentRole}
        c = self._valid(impact_matrix=matrix)
        assert len(c.impact_matrix) == len(AgentRole)

    def test_context_insight_requires_escalation(self):
        insight = ContextInsight(
            match_id="fixture_12345",
            rationale="Key midfielder suspended after red card accumulation",
            probability_adjustment=-0.05,
            confidence=0.7,
        )
        with pytest.raises(ValidationError, match="escalated"):
            self._valid(escalated=False, context_insight=insight)

    def test_context_insight_with_escalation_ok(self):
        insight = ContextInsight(
            match_id="fixture_12345",
            rationale="Key midfielder suspended after red card accumulation",
            probability_adjustment=-0.05,
            confidence=0.7,
        )
        c = self._valid(escalated=True, context_insight=insight)
        assert c.context_insight is not None

    def test_probability_range(self):
        with pytest.raises(ValidationError, match="consensus_probability"):
            self._valid(consensus_probability=1.1)

    def test_empty_impact_matrix_ok(self):
        c = self._valid(impact_matrix={})
        assert c.impact_matrix == {}


# ---------------------------------------------------------------------------
# NoBetSignal
# ---------------------------------------------------------------------------

class TestNoBetSignal:

    def test_valid_no_bet(self):
        s = NoBetSignal(
            match_id="fixture_12345",
            market_id=MarketType.MATCH_WINNER,
            reason="High weighted disagreement",
            agent_predictions={"FormAgent": 0.65, "MarketAgent": 0.38},
        )
        assert s.reason == "High weighted disagreement"

    def test_no_bet_all_below_threshold(self):
        s = NoBetSignal(
            match_id="fixture_12345",
            market_id=MarketType.BTTS,
            reason="All agents below minimum track score threshold",
        )
        assert s.agent_predictions == {}


# ---------------------------------------------------------------------------
# AgentTrackRecord
# ---------------------------------------------------------------------------

class TestAgentTrackRecord:

    def test_defaults(self):
        t = AgentTrackRecord(agent_id=AgentRole.FORM, league_id=78)
        assert t.ema_ev_brier == 0.22
        assert t.ema_calibration == 0.10
        assert t.total_predictions == 0

    def test_negative_predictions_rejected(self):
        with pytest.raises(ValidationError, match="total_predictions"):
            AgentTrackRecord(
                agent_id=AgentRole.FORM,
                league_id=78,
                total_predictions=-1,
            )


# ---------------------------------------------------------------------------
# DebateSession (full audit trail)
# ---------------------------------------------------------------------------

class TestDebateSession:

    def _build_session(self, escalate: bool):
        now = datetime.now(timezone.utc)
        analyses = [
            AgentAnalysis(
                agent_id=role,
                match_id="fixture_99",
                market_id=MarketType.MATCH_WINNER,
                prediction=0.50,
                confidence=0.7,
            )
            for role in [AgentRole.FORM, AgentRole.TACTICAL, AgentRole.MARKET, AgentRole.HISTORICAL]
        ]
        calibrated = [
            CalibratedAnalysis(original=a, calibrated_prediction=0.52, shift=0.02)
            for a in analyses
        ]
        escalation = EscalationDecision(
            should_escalate=escalate,
            reasons=[EscalationReason.ANOMALY_FLAG] if escalate else [],
            pre_consensus_probability=0.50,
            interim_edge=0.12 if escalate else 0.02,
        )
        context = None
        if escalate:
            context = ContextInsight(
                match_id="fixture_99",
                rationale="Manager confirmed experimental formation in press conference",
                probability_adjustment=-0.05,
                confidence=0.6,
            )
        consensus = ConsensusResult(
            match_id="fixture_99",
            market_id=MarketType.MATCH_WINNER,
            consensus_probability=0.47 if escalate else 0.52,
            is_bet_recommended=False if escalate else True,
            kelly_fraction=0.0 if escalate else 0.015,
            rationale="Edge reduced after context" if escalate else "Positive edge",
            escalated=escalate,
            context_insight=context,
        )
        return DebateSession(
            match_id="fixture_99",
            market_id=MarketType.MATCH_WINNER,
            round_1a=analyses,
            round_1b=calibrated,
            escalation=escalation,
            round_2=context,
            consensus=consensus,
            started_at=now,
        )

    def test_full_session_no_escalation(self):
        s = self._build_session(escalate=False)
        assert s.round_2 is None
        assert len(s.round_1a) == 4

    def test_full_session_with_escalation(self):
        s = self._build_session(escalate=True)
        assert s.round_2 is not None
        assert s.consensus.escalated is True

    def test_escalation_without_round_2_rejected(self):
        now = datetime.now(timezone.utc)
        analyses = [
            AgentAnalysis(
                agent_id=AgentRole.FORM,
                match_id="fixture_99",
                market_id=MarketType.MATCH_WINNER,
                prediction=0.50,
                confidence=0.7,
            )
        ]
        calibrated = [
            CalibratedAnalysis(original=analyses[0], calibrated_prediction=0.52, shift=0.02)
        ]
        escalation = EscalationDecision(
            should_escalate=True,
            reasons=[EscalationReason.HIGH_EDGE],
            pre_consensus_probability=0.50,
            interim_edge=0.15,
        )
        consensus = ConsensusResult(
            match_id="fixture_99",
            market_id=MarketType.MATCH_WINNER,
            consensus_probability=0.52,
            is_bet_recommended=True,
            kelly_fraction=0.02,
            rationale="test",
            escalated=True,
        )
        with pytest.raises(ValidationError, match="round_2"):
            DebateSession(
                match_id="fixture_99",
                market_id=MarketType.MATCH_WINNER,
                round_1a=analyses,
                round_1b=calibrated,
                escalation=escalation,
                round_2=None,
                consensus=consensus,
                started_at=now,
            )
