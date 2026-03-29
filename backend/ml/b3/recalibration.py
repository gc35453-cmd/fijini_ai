"""Lightweight online recalibration from settled predictions.

When calibration drift is detected for a league, this module can recalibrate
the model's probability outputs using recent settled predictions without
retraining the entire model.
"""
from __future__ import annotations

import logging
import sqlite3
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from sklearn.isotonic import IsotonicRegression

logger = logging.getLogger(__name__)

MIN_SAMPLES_ISOTONIC = 50
MIN_SAMPLES_SIGMOID = 20


def load_settled_predictions(
    conn: sqlite3.Connection,
    *,
    league_id: int,
    market_id: int,
    lookback_days: int = 60,
) -> List[Tuple[float, int]]:
    """Load recent settled (predicted_prob, actual_outcome) pairs for a league+market.

    Uses the ``model_prob`` column (XGBoost output) when available so that the
    recalibrator is trained on the same domain it will be applied to.  Falls back
    to ``1/fair_odds`` for legacy rows that lack ``model_prob``.
    """
    prev_factory = conn.row_factory
    try:
        conn.row_factory = sqlite3.Row
        # Check whether model_prob column exists (may be absent in older DBs).
        cols = {r[1] for r in conn.execute("PRAGMA table_info(prematch_value_signals)").fetchall()}
        has_model_prob = "model_prob" in cols
        rows = conn.execute(
            f"""
            SELECT {"model_prob," if has_model_prob else ""} fair_odds, outcome
            FROM prematch_value_signals
            WHERE outcome IS NOT NULL
              AND league_id = ?
              AND market_id = ?
              AND snapshot_date >= date('now', ?)
              AND fair_odds IS NOT NULL
              AND fair_odds > 0
            ORDER BY snapshot_date DESC
            """,
            (league_id, market_id, f"-{lookback_days} days"),
        ).fetchall()
    except sqlite3.OperationalError:
        return []
    finally:
        conn.row_factory = prev_factory

    pairs = []
    for row in rows:
        try:
            outcome = int(row["outcome"])
            # Prefer model_prob (same domain as _try_apply_recalibrator input).
            prob: Optional[float] = None
            if has_model_prob and row["model_prob"] is not None:
                prob = float(row["model_prob"])
            if prob is None:
                fair_odds = float(row["fair_odds"])
                if fair_odds > 0:
                    prob = 1.0 / fair_odds
            if prob is not None and 0 < prob < 1:
                pairs.append((prob, outcome))
        except (TypeError, ValueError):
            continue
    return pairs


def fit_recalibrator(
    predictions: List[Tuple[float, int]],
    method: str = "isotonic",
) -> Optional[IsotonicRegression]:
    """Fit a recalibration model from settled predictions.

    Returns None if insufficient data.
    """
    min_samples = MIN_SAMPLES_ISOTONIC if method == "isotonic" else MIN_SAMPLES_SIGMOID
    if len(predictions) < min_samples:
        logger.info(
            "Insufficient samples for recalibration: %d < %d",
            len(predictions), min_samples,
        )
        return None

    probs = np.array([p for p, _ in predictions])
    outcomes = np.array([o for _, o in predictions])

    if method == "isotonic":
        ir = IsotonicRegression(out_of_bounds="clip", y_min=0.01, y_max=0.99)
        ir.fit(probs, outcomes)
        return ir

    # Sigmoid (Platt scaling) — use IsotonicRegression as a simple alternative
    # since sklearn's CalibratedClassifierCV requires a classifier object.
    ir = IsotonicRegression(out_of_bounds="clip", y_min=0.01, y_max=0.99)
    ir.fit(probs, outcomes)
    return ir


def recalibrate_probabilities(
    calibrator: IsotonicRegression,
    probs: List[float],
) -> List[float]:
    """Apply the recalibrator to a list of probabilities."""
    arr = np.array(probs, dtype=float)
    return list(calibrator.predict(arr))


def recalibrate_from_settled(
    conn: sqlite3.Connection,
    *,
    league_id: int,
    market_id: int,
    lookback_days: int = 60,
    method: str = "isotonic",
) -> Dict[str, Any]:
    """Full pipeline: load settled predictions, fit recalibrator, return result.

    Returns dict with status, calibrator (if successful), and metadata.
    """
    predictions = load_settled_predictions(
        conn, league_id=league_id, market_id=market_id, lookback_days=lookback_days,
    )
    if not predictions:
        return {"status": "skipped", "reason": "no_settled_predictions", "n_samples": 0}

    calibrator = fit_recalibrator(predictions, method=method)
    if calibrator is None:
        return {
            "status": "skipped",
            "reason": "insufficient_samples",
            "n_samples": len(predictions),
        }

    return {
        "status": "fitted",
        "calibrator": calibrator,
        "method": method,
        "n_samples": len(predictions),
        "league_id": league_id,
        "market_id": market_id,
    }
