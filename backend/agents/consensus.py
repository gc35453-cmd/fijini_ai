# backend/agents/consensus.py
"""ConsensusEngine — Round 3 of the Multi-Agent Deliberative System.

Implements multiplicative weighting with EV-Brier track scores,
fractional Kelly stake sizing, and abort signals.

Formulas (from implementation_plan.md v7):

    agreement_bonus = 1 + delta * (agreeing_peers / max(1, n - 1))
    W_i = track_score_ev * ((beta * confidence_i) + (gamma * agreement_bonus_i))

    kelly_fraction = min(max(0, ((b * p) - q) / b) * KELLY_DIVISOR, MAX_KELLY)
"""
from __future__ import annotations

from typing import Dict, List, Optional, Sequence, Union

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
# Tuneable constants
# ---------------------------------------------------------------------------

# Weight formula hyperparameters.
BETA: float = 0.6          # Confidence component weight.
GAMMA: float = 0.4         # Agreement component weight.
DELTA: float = 0.3         # Agreement bonus scaling factor.
AGREEMENT_THRESHOLD: float = 0.05  # Max |p_i - p_j| to count as "agreeing".

# Minimum track score to participate in consensus.
MIN_TRACK_SCORE: float = 0.0

# Track-score floor for disagreement check.
DISAGREEMENT_TRACK_FLOOR: float = 0.2

# Maximum acceptable spread among qualified agents.
MAX_DISAGREEMENT: float = 0.25

# Kelly sizing.
KELLY_DIVISOR: float = 0.25   # 1/4 Kelly.
MAX_KELLY: float = 0.05       # 5% hard cap.


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _extract_prediction(entry: Union[AgentAnalysis, CalibratedAnalysis]) -> float:
    """Return the best available prediction from an analysis entry."""
    if isinstance(entry, CalibratedAnalysis):
        return entry.calibrated_prediction
    return entry.prediction


def _extract_agent(entry: Union[AgentAnalysis, CalibratedAnalysis]) -> AgentAnalysis:
    """Return the underlying AgentAnalysis."""
    if isinstance(entry, CalibratedAnalysis):
        return entry.original
    return entry


def _compute_agreement_bonus(
    prediction: float,
    all_predictions: Sequence[float],
    threshold: float = AGREEMENT_THRESHOLD,
) -> float:
    """Count how many peers agree and compute the bonus multiplier.

    agreement_bonus = 1 + delta * (agreeing_peers / max(1, n - 1))

    A peer "agrees" when ``|p - prediction| <= threshold``.
    Self-exclusion uses an epsilon comparison instead of strict ``!=``
    so that peers whose predictions coincidentally match exactly are
    still counted as agreeing.
    """
    n = len(all_predictions)
    denominator = max(1, n - 1)
    if n <= 1:
        agreeing_peers = 0
    else:
        # Count all peers within threshold, then subtract one for self.
        within_threshold = sum(
            1 for p in all_predictions
            if abs(p - prediction) <= threshold
        )
        # Subtract 1 to exclude self (the prediction itself is in all_predictions).
        agreeing_peers = max(0, within_threshold - 1)
    return 1.0 + DELTA * (agreeing_peers / denominator)


def _compute_weight(
    track_score_ev: float,
    confidence: float,
    agreement_bonus: float,
) -> float:
    """Multiplicative weight: W_i = track_score_ev * (β·confidence + γ·agreement_bonus)."""
    return track_score_ev * (BETA * confidence + GAMMA * agreement_bonus)


def _kelly_fraction(consensus_prob: float, decimal_odds: float) -> float:
    """Fractional Kelly with hard cap.

    raw_kelly = ((b * p) - q) / b
    fraction  = min(max(0, raw_kelly) * KELLY_DIVISOR, MAX_KELLY)
    """
    b = decimal_odds - 1.0
    if b <= 0:
        return 0.0
    q = 1.0 - consensus_prob
    raw = ((b * consensus_prob) - q) / b
    return min(max(0.0, raw) * KELLY_DIVISOR, MAX_KELLY)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def build_consensus(
    analyses: List[Union[AgentAnalysis, CalibratedAnalysis]],
    track_records: Dict[AgentRole, AgentTrackRecord],
    match_id: str,
    market_id: MarketType,
    decimal_odds: float,
) -> Union[ConsensusResult, NoBetSignal]:
    """Run the consensus engine and return a result or abort signal.

    Parameters
    ----------
    analyses:
        Round 1a (AgentAnalysis) or Round 1b (CalibratedAnalysis) outputs.
    track_records:
        Per-agent track records for the relevant league.
    match_id:
        Fixture identifier.
    market_id:
        Betting market being evaluated.
    decimal_odds:
        Decimal odds offered by the execution bookmaker.

    Returns
    -------
    ConsensusResult if a bet is recommended (or not, with kelly=0),
    NoBetSignal if an abort condition is triggered.
    """
    if not analyses:
        return NoBetSignal(
            match_id=match_id,
            market_id=market_id,
            reason="No agent analyses provided",
        )

    # --- Extract predictions and track scores ---
    predictions: List[float] = []
    agents: List[AgentAnalysis] = []
    scores: List[float] = []

    for entry in analyses:
        agent = _extract_agent(entry)
        pred = _extract_prediction(entry)
        record = track_records.get(agent.agent_id)
        track_ev = record.ema_ev_brier if record is not None else 0.0

        agents.append(agent)
        predictions.append(pred)
        scores.append(track_ev)

    # --- Compute per-agent weights ---
    agreement_bonuses: List[float] = []
    for pred in predictions:
        bonus = _compute_agreement_bonus(pred, predictions)
        agreement_bonuses.append(bonus)

    weights: List[float] = []
    for i in range(len(agents)):
        w = _compute_weight(scores[i], agents[i].confidence, agreement_bonuses[i])
        weights.append(w)

    total_weight = sum(weights)

    # --- Abort: total weight effectively zero ---
    if total_weight < 1e-12:
        return NoBetSignal(
            match_id=match_id,
            market_id=market_id,
            reason="All agents below minimum track score threshold",
            agent_predictions={
                agents[i].agent_id.value: predictions[i]
                for i in range(len(agents))
            },
        )

    # --- Abort: high weighted disagreement ---
    qualified_preds = [
        predictions[i] for i in range(len(agents))
        if scores[i] >= DISAGREEMENT_TRACK_FLOOR
    ]
    if len(qualified_preds) >= 2:
        spread = max(qualified_preds) - min(qualified_preds)
        if spread > MAX_DISAGREEMENT:
            return NoBetSignal(
                match_id=match_id,
                market_id=market_id,
                reason="High weighted disagreement",
                agent_predictions={
                    agents[i].agent_id.value: predictions[i]
                    for i in range(len(agents))
                },
            )

    # --- Weighted consensus probability ---
    consensus_prob = sum(
        weights[i] * predictions[i] for i in range(len(agents))
    ) / total_weight

    # Clamp to [0, 1] for numerical safety.
    consensus_prob = max(0.0, min(1.0, consensus_prob))

    # --- Impact matrix ---
    # Each agent's impact = how much its weighted prediction deviates from
    # the unweighted mean, scaled by its weight share.
    unweighted_mean = sum(predictions) / len(predictions)
    impact_matrix: Dict[str, float] = {}
    for i in range(len(agents)):
        weight_share = weights[i] / total_weight
        impact = weight_share * (predictions[i] - unweighted_mean)
        impact_matrix[agents[i].agent_id.value] = round(impact, 6)

    # --- Kelly fraction ---
    kelly = _kelly_fraction(consensus_prob, decimal_odds)

    # --- Edge ---
    edge = (consensus_prob * decimal_odds) - 1.0
    is_bet = kelly > 1e-9 and edge > 1e-9

    participating = [agents[i].agent_id for i in range(len(agents))]

    return ConsensusResult(
        match_id=match_id,
        market_id=market_id,
        consensus_probability=round(consensus_prob, 6),
        is_bet_recommended=is_bet,
        kelly_fraction=round(kelly, 6),
        rationale=(
            f"Consensus edge {edge:+.4f} from {len(agents)} agents, "
            f"Kelly {kelly:.4f} (1/4 fractional, 5% cap)"
        ),
        impact_matrix=impact_matrix,
        participating_agents=participating,
    )
