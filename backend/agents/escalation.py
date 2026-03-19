# backend/agents/escalation.py
"""EscalationGate — decides whether to invoke the ContextAgent (Round 2).

Triggers escalation when:
  - Interim edge > threshold (default 10%), OR
  - Any agent raised an anomaly_flag, OR
  - market_shock=True (odds moved > 3σ — forced by MarketStreamService)
"""
from __future__ import annotations

import logging
from typing import List

from backend.agents.schemas import (
    AgentAnalysis,
    EscalationDecision,
    EscalationReason,
)

logger = logging.getLogger(__name__)

DEFAULT_EDGE_THRESHOLD: float = 0.10


def evaluate_escalation(
    analyses: List[AgentAnalysis],
    decimal_odds: float,
    edge_threshold: float = DEFAULT_EDGE_THRESHOLD,
    market_shock: bool = False,
) -> EscalationDecision:
    """Evaluate whether the debate should escalate to the ContextAgent.

    Parameters
    ----------
    analyses : list[AgentAnalysis]
        Round 1a outputs from quantitative agents.
    decimal_odds : float
        Execution bookmaker decimal odds.
    edge_threshold : float
        Minimum interim edge to trigger escalation (default 0.10 = 10%).
    market_shock : bool
        If True, force escalation due to a detected odds anomaly (> 3σ).

    Returns
    -------
    EscalationDecision
    """
    if not analyses:
        return EscalationDecision(
            should_escalate=market_shock,
            reasons=[EscalationReason.MARKET_SHOCK] if market_shock else [],
            pre_consensus_probability=0.0,
            interim_edge=0.0,
            edge_threshold=edge_threshold,
        )

    # Pre-consensus probability = simple average of agent predictions.
    pre_consensus_p = sum(a.prediction for a in analyses) / len(analyses)

    # Interim edge = (p * odds) - 1.0
    interim_edge = (pre_consensus_p * decimal_odds) - 1.0

    reasons: List[EscalationReason] = []

    # Market shock forces escalation unconditionally.
    if market_shock:
        reasons.append(EscalationReason.MARKET_SHOCK)

    # Check edge threshold.
    if interim_edge > edge_threshold:
        reasons.append(EscalationReason.HIGH_EDGE)

    # Check anomaly flags.
    anomaly_agents = [a for a in analyses if a.anomaly_flag]
    if anomaly_agents:
        reasons.append(EscalationReason.ANOMALY_FLAG)

    should_escalate = len(reasons) > 0

    if should_escalate:
        anomaly_details = [
            f"{a.agent_id.value}: {a.anomaly_context or 'no context'}"
            for a in anomaly_agents
        ]
        logger.warning(
            "EscalationGate TRIGGERED: reasons=%s interim_edge=%.4f "
            "pre_consensus_p=%.4f anomalies=%s",
            [r.value for r in reasons],
            interim_edge,
            pre_consensus_p,
            anomaly_details or "none",
        )

    return EscalationDecision(
        should_escalate=should_escalate,
        reasons=reasons,
        pre_consensus_probability=round(pre_consensus_p, 6),
        interim_edge=round(interim_edge, 6),
        edge_threshold=edge_threshold,
    )
