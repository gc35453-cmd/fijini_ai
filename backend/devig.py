"""Odds devigging methods for fair probability estimation.

Two methods are provided:

- **Power Method** (Logarithmic Method): Corrects for the favourite-longshot
  bias (FLB) by solving ``sum(p_i^(1/k)) = 1`` via Newton-Raphson.  This is
  the recommended method for sharp bookmakers like Pinnacle.

- **Proportional normalization** (legacy): Divides each implied probability by
  the overround.  Distributes margin evenly — does *not* account for FLB.
"""
from __future__ import annotations

import logging
import math
from typing import Dict

logger = logging.getLogger(__name__)


def power_devig(
    implied_probs: Dict[str, float],
    tol: float = 1e-12,
    max_iter: int = 50,
) -> Dict[str, float]:
    """Devig implied probabilities using the Power Method.

    Finds *k* such that ``sum(p_i^(1/k)) = 1.0``, then returns
    ``{selection: p_i^(1/k)}`` — fair probabilities summing to 1.0.

    Falls back to :func:`proportional_devig` when the overround is ≤ 1
    or Newton-Raphson fails to converge (should not happen for realistic
    sports-betting overrounds).

    Parameters
    ----------
    implied_probs : dict[str, float]
        Mapping of selection keys to raw implied probabilities
        (i.e. ``1 / decimal_odds``).
    tol : float
        Convergence tolerance for Newton-Raphson.
    max_iter : int
        Maximum iterations.

    Returns
    -------
    dict[str, float]
        Fair (devigged) probabilities summing to 1.0.
    """
    keys = list(implied_probs.keys())
    probs = [implied_probs[k] for k in keys]

    if not probs:
        return {}

    # Non-positive implied probs are degenerate — fall back.
    if any(p <= 0 for p in probs):
        return proportional_devig(implied_probs)

    overround = sum(probs)
    if overround <= 1.0 + tol:
        # No margin to remove — normalise to exactly 1.0.
        return {k: p / max(overround, 1e-15) for k, p in zip(keys, probs)}

    # --- Newton-Raphson to solve f(k) = sum(p_i^(1/k)) - 1 = 0 -----------
    log_probs = [math.log(p) for p in probs]
    k = 1.0  # starting point: f(1) = overround - 1 > 0

    for _ in range(max_iter):
        if k <= 0:
            logger.warning(
                "power_devig: k went non-positive (%.6f), falling back to proportional.",
                k,
            )
            return proportional_devig(implied_probs)

        inv_k = 1.0 / k
        pk = [p ** inv_k for p in probs]
        f_val = sum(pk) - 1.0

        if abs(f_val) < tol:
            break

        # f'(k) = sum(p_i^(1/k) * (-ln(p_i)) / k^2)
        k_sq = k * k
        fp_val = sum(pki * (-lp / k_sq) for pki, lp in zip(pk, log_probs))

        if abs(fp_val) < 1e-30:
            break  # derivative essentially zero — accept current k

        k -= f_val / fp_val
    else:
        # Did not converge — should not happen for normal overrounds.
        logger.warning(
            "power_devig: Newton-Raphson did not converge after %d "
            "iterations (overround=%.4f). Falling back to proportional.",
            max_iter,
            overround,
        )
        return proportional_devig(implied_probs)

    # Compute final fair probabilities.
    if k <= 0:
        logger.warning("power_devig: final k non-positive (%.6f), falling back.", k)
        return proportional_devig(implied_probs)
    inv_k = 1.0 / k
    return {key: p ** inv_k for key, p in zip(keys, probs)}


def proportional_devig(implied_probs: Dict[str, float]) -> Dict[str, float]:
    """Devig by proportional normalization (legacy method).

    Each implied probability is divided by the overround (sum of all
    implied probabilities).  Does **not** correct for the
    favourite-longshot bias.
    """
    total = sum(implied_probs.values())
    if total <= 0:
        return dict(implied_probs)
    return {k: v / total for k, v in implied_probs.items()}
