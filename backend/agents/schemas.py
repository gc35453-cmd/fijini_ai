# backend/agents/schemas.py
"""Pydantic v2 data contracts for the Multi-Agent Deliberative System.

Strict typing, probability ranges [0, 1], and impact_matrix support
as specified in implementation_plan.md v7.
"""
from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class AgentRole(str, Enum):
    """Identifies each agent in the deliberative system."""
    FORM = "FormAgent"
    TACTICAL = "TacticalAgent"
    MARKET = "MarketAgent"
    HISTORICAL = "HistoricalAgent"
    CALIBRATION = "CalibrationAgent"
    CONTEXT = "ContextAgent"


class MarketType(int, Enum):
    """Supported betting markets."""
    MATCH_WINNER = 1
    OVER_UNDER_25 = 5
    BTTS = 8
    DOUBLE_CHANCE = 10
    ASIAN_HANDICAP = 31
    CORNERS_OU = 45
    CARDS_OU = 80


class EscalationReason(str, Enum):
    """Why a debate was escalated to the ContextAgent."""
    HIGH_EDGE = "edge_above_threshold"
    ANOMALY_FLAG = "anomaly_detected"
    HIGH_DISAGREEMENT = "agent_disagreement"
    MARKET_SHOCK = "market_shock"


# ---------------------------------------------------------------------------
# Agent Analysis (Round 1a output)
# ---------------------------------------------------------------------------

class AgentAnalysis(BaseModel):
    """Output produced by each quantitative agent after Round 1a."""

    model_config = ConfigDict(strict=True)

    agent_id: AgentRole
    match_id: str
    market_id: MarketType
    prediction: float = Field(ge=0.0, le=1.0)
    confidence: float = Field(ge=0.0, le=1.0)
    anomaly_flag: bool = False
    anomaly_context: Optional[str] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @field_validator("anomaly_context")
    @classmethod
    def anomaly_context_requires_flag(cls, v: Optional[str], info: Any) -> Optional[str]:
        if v is not None and not info.data.get("anomaly_flag", False):
            raise ValueError("anomaly_context provided but anomaly_flag is False")
        return v


# ---------------------------------------------------------------------------
# Calibration output (Round 1b)
# ---------------------------------------------------------------------------

class CalibratedAnalysis(BaseModel):
    """Calibration-adjusted analysis wrapping an original AgentAnalysis."""

    model_config = ConfigDict(strict=True)

    original: AgentAnalysis
    calibrated_prediction: float = Field(ge=0.0, le=1.0)
    calibration_method: str = "sigmoid"
    shift: float = Field(
        description="calibrated_prediction - original.prediction",
    )

    @model_validator(mode="after")
    def validate_shift(self) -> "CalibratedAnalysis":
        expected = round(self.calibrated_prediction - self.original.prediction, 10)
        if round(self.shift, 10) != expected:
            raise ValueError(
                f"shift ({self.shift}) must equal "
                f"calibrated_prediction - original.prediction ({expected})"
            )
        return self


# ---------------------------------------------------------------------------
# Escalation Gate (between Round 1b and Round 2)
# ---------------------------------------------------------------------------

class EscalationDecision(BaseModel):
    """Decision produced by the EscalationGate."""

    model_config = ConfigDict(strict=True)

    should_escalate: bool
    reasons: List[EscalationReason] = Field(default_factory=list)
    pre_consensus_probability: float = Field(ge=0.0, le=1.0)
    interim_edge: float = Field(
        description="(pre_consensus_p * decimal_odds) - 1.0",
    )
    edge_threshold: float = Field(default=0.10, ge=0.0, le=1.0)

    @model_validator(mode="after")
    def reasons_required_when_escalated(self) -> "EscalationDecision":
        if self.should_escalate and not self.reasons:
            raise ValueError("At least one reason is required when should_escalate is True")
        return self


# ---------------------------------------------------------------------------
# Context Agent output (Round 2 — Gemini)
# ---------------------------------------------------------------------------

class ContextInsight(BaseModel):
    """Output from the ContextAgent (Gemini 1.5 Pro) after investigating flags."""

    model_config = ConfigDict(strict=True)

    match_id: str
    rationale: str = Field(min_length=10)
    probability_adjustment: float = Field(
        ge=-0.5, le=0.5,
        description="Adjustment to apply to pre-consensus probability",
    )
    tools_used: List[str] = Field(default_factory=list)
    sources: List[str] = Field(default_factory=list)
    confidence: float = Field(ge=0.0, le=1.0)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


# ---------------------------------------------------------------------------
# Consensus Engine (Round 3)
# ---------------------------------------------------------------------------

class NoBetSignal(BaseModel):
    """Returned when the consensus engine decides NOT to bet."""

    model_config = ConfigDict(strict=True)

    match_id: str
    market_id: MarketType
    reason: str
    agent_predictions: Dict[str, float] = Field(
        default_factory=dict,
        description="Agent predictions at the time of rejection",
    )


class ConsensusResult(BaseModel):
    """Final consensus output — the system's betting decision."""

    model_config = ConfigDict(strict=True)

    match_id: str
    market_id: MarketType
    consensus_probability: float = Field(ge=0.0, le=1.0)
    is_bet_recommended: bool
    kelly_fraction: float = Field(ge=0.0, le=0.05)
    rationale: str
    impact_matrix: Dict[str, float] = Field(
        default_factory=dict,
        description=(
            "Per-agent contribution to final probability. "
            'E.g. {"FormAgent": -0.05, "ContextAgent": +0.12}'
        ),
    )
    escalated: bool = False
    context_insight: Optional[ContextInsight] = None
    participating_agents: List[AgentRole] = Field(default_factory=list)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @field_validator("impact_matrix")
    @classmethod
    def validate_impact_keys(cls, v: Dict[str, float]) -> Dict[str, float]:
        valid_ids = {role.value for role in AgentRole}
        for key in v:
            if key not in valid_ids:
                raise ValueError(f"Unknown agent in impact_matrix: {key}")
        return v

    @model_validator(mode="after")
    def context_requires_escalation(self) -> "ConsensusResult":
        if self.context_insight is not None and not self.escalated:
            raise ValueError("context_insight present but escalated is False")
        return self


# ---------------------------------------------------------------------------
# Agent Track Record (EV-Brier evaluation)
# ---------------------------------------------------------------------------

class AgentTrackRecord(BaseModel):
    """Per-agent, per-league performance tracking using EV-Brier metric."""

    model_config = ConfigDict(strict=True)

    agent_id: AgentRole
    league_id: int
    ema_ev_brier: float = Field(
        default=0.22,
        description="Exponential moving average of EV-adjusted Brier score",
    )
    ema_calibration: float = Field(
        default=0.10,
        description="Exponential moving average of calibration error",
    )
    total_predictions: int = Field(default=0, ge=0)
    last_updated: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


# ---------------------------------------------------------------------------
# Debate Session (full audit trail)
# ---------------------------------------------------------------------------

class DebateSession(BaseModel):
    """Complete audit log of a single debate for a match + market."""

    model_config = ConfigDict(strict=True)

    match_id: str
    market_id: MarketType
    round_1a: List[AgentAnalysis]
    round_1b: List[CalibratedAnalysis]
    escalation: EscalationDecision
    round_2: Optional[ContextInsight] = None
    consensus: ConsensusResult
    started_at: datetime
    completed_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    cache_key: Optional[str] = None

    @model_validator(mode="after")
    def round_2_matches_escalation(self) -> "DebateSession":
        if self.escalation.should_escalate and self.round_2 is None:
            raise ValueError("round_2 (ContextInsight) required when escalation triggered")
        if not self.escalation.should_escalate and self.round_2 is not None:
            raise ValueError("round_2 should be None when no escalation")
        return self
