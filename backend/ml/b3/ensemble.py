"""Ensemble models for B3: weighted average and stacked ensembles.

Both ensemble classes implement ``predict_proba(X)`` and are compatible
with ``CalibratedClassifierCV`` and ``joblib`` serialization.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

import numpy as np
from sklearn.base import BaseEstimator, ClassifierMixin
from sklearn.linear_model import LogisticRegression


class WeightedAverageEnsemble(BaseEstimator, ClassifierMixin):
    """Average ``predict_proba`` outputs from multiple models with optional weights."""

    def __init__(
        self,
        models: Sequence[Any],
        weights: Optional[Sequence[float]] = None,
    ) -> None:
        self.models = list(models)
        if weights is not None:
            w = np.array(weights, dtype=float)
            self.weights = (w / w.sum()).tolist()
        else:
            self.weights = [1.0 / len(models)] * len(models)

    def fit(self, X: Any, y: Any) -> "WeightedAverageEnsemble":
        """Fit all base models."""
        for model in self.models:
            model.fit(X, y)
        self.classes_ = np.unique(y)
        return self

    def predict_proba(self, X: Any) -> np.ndarray:
        probas = [
            np.array(model.predict_proba(X)) * w
            for model, w in zip(self.models, self.weights)
        ]
        return np.sum(probas, axis=0)

    def predict(self, X: Any) -> np.ndarray:
        proba = self.predict_proba(X)
        return np.argmax(proba, axis=1)


class StackedEnsemble(BaseEstimator, ClassifierMixin):
    """Stacked ensemble: LogisticRegression meta-learner on concatenated base model outputs."""

    def __init__(
        self,
        base_models: Sequence[Any],
        meta_model: Optional[Any] = None,
    ) -> None:
        self.base_models = list(base_models)
        self.meta_model = meta_model or LogisticRegression(max_iter=1000, solver="lbfgs")

    def _base_probas(self, X: Any) -> np.ndarray:
        """Concatenate predict_proba outputs from all base models."""
        all_probas = [np.array(model.predict_proba(X)) for model in self.base_models]
        return np.hstack(all_probas)

    def fit(self, X: Any, y: Any) -> "StackedEnsemble":
        """Fit base models on X, then fit meta-model on out-of-fold predictions.

        Uses 3-fold cross-validated predictions for the meta-learner training data
        to avoid data leakage (base models would overfit on their own training data).
        After producing OOF predictions, re-fits each base model on the full dataset.
        """
        from sklearn.model_selection import cross_val_predict

        # Produce out-of-fold predictions for meta-learner training.
        oof_probas = []
        for model in self.base_models:
            oof_proba = cross_val_predict(
                model, X, y, cv=3, method="predict_proba",
            )
            oof_probas.append(oof_proba)
        meta_X = np.hstack(oof_probas)
        self.meta_model.fit(meta_X, y)

        # Re-fit base models on full training data for inference.
        for model in self.base_models:
            model.fit(X, y)
        self.classes_ = np.unique(y)
        return self

    def predict_proba(self, X: Any) -> np.ndarray:
        meta_X = self._base_probas(X)
        return np.array(self.meta_model.predict_proba(meta_X))

    def predict(self, X: Any) -> np.ndarray:
        proba = self.predict_proba(X)
        return np.argmax(proba, axis=1)


def build_ensemble(
    *,
    market_id: int,
    seed: int,
    n_classes: int,
    method: str = "weighted_average",
    hyperparams: Optional[Dict[str, Any]] = None,
) -> Any:
    """Factory: build an ensemble model for the given market.

    ``method`` must be ``"weighted_average"`` or ``"stacked"``.
    Requires ``lightgbm`` to be installed.
    """
    from backend.ml.b3.training import _build_xgb_classifier

    try:
        from lightgbm import LGBMClassifier
    except ImportError as e:
        raise ImportError(
            "lightgbm is required for ensemble models. Install with: pip install lightgbm"
        ) from e

    xgb_model = _build_xgb_classifier(
        market_id=market_id,
        seed=seed,
        n_classes=n_classes,
        hyperparams=hyperparams,
    )

    lgbm_kwargs: Dict[str, Any] = {
        "n_estimators": (hyperparams or {}).get("n_estimators", 200),
        "max_depth": (hyperparams or {}).get("max_depth", 4),
        "learning_rate": (hyperparams or {}).get("learning_rate", 0.05),
        "subsample": (hyperparams or {}).get("subsample", 1.0),
        "colsample_bytree": (hyperparams or {}).get("colsample_bytree", 1.0),
        "random_state": int(seed),
        "n_jobs": 1,
        "verbose": -1,
    }

    if int(market_id) == 1:
        lgbm_kwargs["objective"] = "multiclass"
        lgbm_kwargs["num_class"] = int(n_classes)
    else:
        lgbm_kwargs["objective"] = "binary"

    lgbm_model = LGBMClassifier(**lgbm_kwargs)

    if method == "weighted_average":
        return WeightedAverageEnsemble(models=[xgb_model, lgbm_model])
    elif method == "stacked":
        return StackedEnsemble(base_models=[xgb_model, lgbm_model])
    else:
        raise ValueError(f"Unknown ensemble method: {method}. Use 'weighted_average' or 'stacked'.")
