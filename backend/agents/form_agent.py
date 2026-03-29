# backend/agents/form_agent.py
"""FormAgent — wraps B3 model predictions as AgentAnalysis.

Loads B3 v3 artifacts from ml_model/artifacts/b3/, builds the runtime
feature vector for a given fixture, and maps model output to the
AgentAnalysis contract.

Confidence is derived from the calibrated probability distribution:
    confidence = 1 - entropy(probs) / log(n_classes)
This measures how decisive the model is — a uniform distribution yields
confidence=0, a one-hot yields confidence=1.
"""
from __future__ import annotations

import math
import sqlite3
from typing import Dict, List, Optional, Tuple

import pandas as pd

from backend.agents.schemas import AgentAnalysis, AgentRole, MarketType
from backend.ml.b3.constants import (
    B3_V1_SCHEMA_VERSION,
    B3_V3_SCHEMA_VERSION,
    B3_V4_SCHEMA_VERSION,
    B3_V5_SCHEMA_VERSION,
    B3_V6_SCHEMA_VERSION,
    B3_V7_SCHEMA_VERSION,
    SCHEMA_VERSION as B3_SCHEMA_VERSION,
)
from backend.ml.b3.dataset import (
    build_runtime_feature_vector as build_b3_runtime_feature_vector,
)
from backend.services.papertrade_b2_model_registry import get_market_bundle


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _entropy_confidence(probs: List[float]) -> float:
    """Compute confidence from probability distribution via normalised entropy.

    confidence = 1 - H(probs) / log(n)

    Returns 0.0 for uniform, 1.0 for deterministic, clamped to [0, 1].
    """
    n = len(probs)
    if n <= 1:
        return 1.0
    max_entropy = math.log(n)
    if max_entropy == 0:
        return 1.0
    entropy = -sum(p * math.log(p) for p in probs if p > 0)
    confidence = 1.0 - (entropy / max_entropy)
    return max(0.0, min(1.0, confidence))


def _resolve_league_id(conn: sqlite3.Connection, fixture_id: int) -> Optional[int]:
    """Look up league_id for a fixture."""
    row = conn.execute(
        "SELECT league_id FROM fixtures_results WHERE fixture_id = ?",
        (fixture_id,),
    ).fetchone()
    return int(row[0]) if row else None


# ---------------------------------------------------------------------------
# FormAgent
# ---------------------------------------------------------------------------

class FormAgent:
    """Quantitative agent backed by B3 XGBoost models.

    Usage::

        agent = FormAgent()
        analysis = agent.analyze(conn, fixture_id=12345, market_id=MarketType.MATCH_WINNER)
    """

    ROLE = AgentRole.FORM

    def analyze(
        self,
        conn: sqlite3.Connection,
        *,
        fixture_id: int,
        market_id: MarketType,
    ) -> Optional[AgentAnalysis]:
        """Produce an AgentAnalysis for a single fixture + market.

        Returns ``None`` if the model or feature vector is unavailable.
        """
        match_id = f"fixture_{fixture_id}"
        league_id = _resolve_league_id(conn, fixture_id)

        # --- Load bundle ---
        bundle, error = get_market_bundle(int(market_id), league_id=league_id)
        if bundle is None:
            return None

        metadata = bundle["metadata"]
        model = bundle["model"]
        feature_names: List[str] = list(metadata.get("feature_names") or [])
        class_order: List[str] = list(metadata.get("class_order") or [])
        schema_version = str(metadata.get("schema_version", ""))

        # --- Build feature vector ---
        if schema_version not in (B3_SCHEMA_VERSION, B3_V7_SCHEMA_VERSION, B3_V6_SCHEMA_VERSION, B3_V5_SCHEMA_VERSION, B3_V4_SCHEMA_VERSION, B3_V3_SCHEMA_VERSION, B3_V1_SCHEMA_VERSION):
            return None  # FormAgent only handles B3

        windows = tuple(metadata.get("windows") or (5, 10))
        feature_vector = build_b3_runtime_feature_vector(
            conn, fixture_id=fixture_id, windows=windows,
        )
        if feature_vector is None:
            return None

        # --- Predict ---
        X = pd.DataFrame(
            [{fn: float(feature_vector[fn]) for fn in feature_names}],
            columns=feature_names,
        )
        raw_proba = model.predict_proba(X)
        if len(raw_proba) != 1:
            return None

        probs = list(raw_proba[0])

        # --- Map to selection keys ---
        prob_map: Dict[str, float] = {}
        for i, label in enumerate(class_order):
            prob_map[label] = float(probs[i])

        # --- Primary prediction ---
        # For Market 1: prediction = P(home win) — the actionable probability
        # For Market 5: prediction = P(over 2.5)
        # For Market 8: prediction = P(BTTS yes)
        primary_key = class_order[0]  # "home", "over", "yes"
        prediction = prob_map[primary_key]

        # --- Confidence from entropy ---
        confidence = _entropy_confidence(probs)

        return AgentAnalysis(
            agent_id=self.ROLE,
            match_id=match_id,
            market_id=market_id,
            prediction=prediction,
            confidence=confidence,
            metadata={
                "schema_version": schema_version,
                "league_id": league_id,
                "prob_map": prob_map,
                "calibration_method": str(metadata.get("calibration_method", "unknown")),
            },
        )

    async def analyze_async(
        self,
        conn: sqlite3.Connection,
        *,
        fixture_id: int,
        market_id: MarketType,
    ) -> Optional[AgentAnalysis]:
        """Async wrapper for use with asyncio.gather in the orchestrator."""
        return self.analyze(conn, fixture_id=fixture_id, market_id=market_id)
