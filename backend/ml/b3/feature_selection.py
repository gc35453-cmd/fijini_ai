"""SHAP-based feature importance analysis for B3 models."""
from __future__ import annotations

import json
import os
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd


def _unwrap_base_estimator(model: Any) -> List[Any]:
    """Unwrap CalibratedClassifierCV or ensemble to get tree-based base estimator(s).

    Returns a list of base estimators suitable for TreeExplainer.
    """
    from sklearn.calibration import CalibratedClassifierCV
    from sklearn.frozen import FrozenEstimator

    from backend.ml.b3.ensemble import StackedEnsemble, WeightedAverageEnsemble

    # Unwrap FrozenEstimator.
    if isinstance(model, FrozenEstimator):
        return _unwrap_base_estimator(model.estimator)

    # Unwrap CalibratedClassifierCV.
    if isinstance(model, CalibratedClassifierCV):
        if hasattr(model, "calibrated_classifiers_") and model.calibrated_classifiers_:
            inner = model.calibrated_classifiers_[0].estimator
            return _unwrap_base_estimator(inner)
        if hasattr(model, "estimator"):
            return _unwrap_base_estimator(model.estimator)
        return [model]

    # Unwrap ensemble models by type (not hasattr, to avoid MagicMock false positives).
    if isinstance(model, WeightedAverageEnsemble):
        return list(model.models)
    if isinstance(model, StackedEnsemble):
        return list(model.base_models)

    return [model]


def compute_shap_importance(
    model: Any,
    X: pd.DataFrame,
    *,
    max_samples: int = 500,
) -> pd.DataFrame:
    """Compute mean |SHAP| importance per feature.

    Returns DataFrame with columns: feature, mean_abs_shap, rank.
    Uses TreeExplainer for XGBoost/LightGBM models.
    Subsamples X to max_samples for performance.
    """
    import shap

    if len(X) > max_samples:
        X_sample = X.sample(n=max_samples, random_state=42)
    else:
        X_sample = X

    base_estimators = _unwrap_base_estimator(model)

    # Compute SHAP values per base estimator and average.
    all_importances: List[np.ndarray] = []
    for estimator in base_estimators:
        explainer = shap.TreeExplainer(estimator)
        shap_values = explainer.shap_values(X_sample)

        # shap_values can be a list (one per class), a 3D array
        # (samples, features, classes), or a 2D array (binary).
        if isinstance(shap_values, list):
            abs_vals = np.mean([np.abs(sv) for sv in shap_values], axis=0)
        elif shap_values.ndim == 3:
            abs_vals = np.mean(np.abs(shap_values), axis=2)
        else:
            abs_vals = np.abs(shap_values)

        # Mean across samples → 1D array of shape (n_features,).
        mean_abs = np.mean(abs_vals, axis=0)
        all_importances.append(mean_abs)

    # Average across estimators.
    combined = np.mean(all_importances, axis=0)

    df = pd.DataFrame({
        "feature": list(X.columns),
        "mean_abs_shap": combined,
    })
    df = df.sort_values("mean_abs_shap", ascending=False).reset_index(drop=True)
    df["rank"] = range(1, len(df) + 1)

    return df


def select_features(
    importance_df: pd.DataFrame,
    *,
    min_importance_threshold: float = 0.001,
    top_k: Optional[int] = None,
) -> List[str]:
    """Return feature names to keep based on importance thresholds."""
    filtered = importance_df[importance_df["mean_abs_shap"] >= min_importance_threshold]

    if top_k is not None and top_k > 0:
        filtered = filtered.head(top_k)

    return list(filtered["feature"])


def generate_shap_report(
    model: Any,
    X: pd.DataFrame,
    *,
    feature_names: List[str],
    market_id: int,
    output_dir: str,
    max_samples: int = 500,
) -> Dict[str, Any]:
    """Generate SHAP report: importance ranking, summary stats, drop recommendations."""
    importance_df = compute_shap_importance(model, X, max_samples=max_samples)

    total_importance = float(importance_df["mean_abs_shap"].sum())
    low_importance = importance_df[importance_df["mean_abs_shap"] < 0.001]
    cumulative = importance_df["mean_abs_shap"].cumsum() / total_importance if total_importance > 0 else importance_df["mean_abs_shap"]

    top_90_idx = (cumulative >= 0.90).idxmax() if total_importance > 0 else len(importance_df) - 1
    top_90_features = int(top_90_idx) + 1

    report = {
        "market_id": int(market_id),
        "n_features": len(feature_names),
        "n_samples_used": min(max_samples, len(X)),
        "total_importance": round(total_importance, 6),
        "top_90_pct_features": top_90_features,
        "low_importance_features": list(low_importance["feature"]),
        "n_low_importance": len(low_importance),
        "rankings": [
            {
                "rank": int(row["rank"]),
                "feature": str(row["feature"]),
                "mean_abs_shap": round(float(row["mean_abs_shap"]), 6),
                "cumulative_pct": round(float(cumulative.iloc[idx]) * 100, 2) if total_importance > 0 else 0.0,
            }
            for idx, (_, row) in enumerate(importance_df.iterrows())
        ],
    }

    os.makedirs(output_dir, exist_ok=True)
    report_path = os.path.join(output_dir, f"shap_report_market_{market_id}.json")
    with open(report_path, "w") as f:
        json.dump(report, f, indent=2)

    return report


def load_shap_feature_subsets(
    reports_dir: str = "ml_model/shap_reports",
    *,
    cumulative_threshold: float = 90.0,
) -> Dict[int, Optional[List[str]]]:
    """Load SHAP reports and build per-market feature subsets.

    Returns a dict mapping market_id → list of feature names covering
    ``cumulative_threshold``% of importance (or None if no report exists).
    """
    subsets: Dict[int, Optional[List[str]]] = {}
    if not os.path.isdir(reports_dir):
        return subsets
    for fname in os.listdir(reports_dir):
        if not fname.startswith("shap_report_market_") or not fname.endswith(".json"):
            continue
        path = os.path.join(reports_dir, fname)
        with open(path) as f:
            report = json.load(f)
        mid = int(report["market_id"])
        features: List[str] = []
        for r in report["rankings"]:
            features.append(r["feature"])
            if r["cumulative_pct"] >= cumulative_threshold:
                break
        subsets[mid] = features if features else None
    return subsets
