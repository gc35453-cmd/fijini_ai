"""Tests for SHAP-based feature selection."""
from __future__ import annotations

from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd
import pytest

from backend.ml.b3.ensemble import StackedEnsemble, WeightedAverageEnsemble
from backend.ml.b3.feature_selection import (
    _unwrap_base_estimator,
    compute_shap_importance,
    select_features,
)


def _make_mock_model(n_features: int = 5, n_classes: int = 2):
    """Create a mock model with predict_proba."""
    model = MagicMock()
    model.predict_proba.return_value = np.random.rand(10, n_classes)
    return model


def _make_importance_df(n_features: int = 10) -> pd.DataFrame:
    """Create a synthetic importance DataFrame."""
    importances = np.linspace(0.1, 0.001, n_features)
    df = pd.DataFrame({
        "feature": [f"feature_{i}" for i in range(n_features)],
        "mean_abs_shap": importances,
    })
    df = df.sort_values("mean_abs_shap", ascending=False).reset_index(drop=True)
    df["rank"] = range(1, len(df) + 1)
    return df


class TestUnwrapBaseEstimator:
    def test_unwrap_plain_model(self):
        model = MagicMock()
        result = _unwrap_base_estimator(model)
        assert len(result) == 1
        assert result[0] is model

    def test_unwrap_calibrated_classifier(self):
        from sklearn.calibration import CalibratedClassifierCV

        base = MagicMock()
        calibrated = MagicMock(spec=CalibratedClassifierCV)
        inner_calibrated = MagicMock()
        inner_calibrated.estimator = base
        calibrated.calibrated_classifiers_ = [inner_calibrated]
        result = _unwrap_base_estimator(calibrated)
        assert len(result) == 1
        assert result[0] is base

    def test_unwrap_weighted_ensemble(self):
        m1 = MagicMock()
        m2 = MagicMock()
        ensemble = WeightedAverageEnsemble(models=[m1, m2])
        result = _unwrap_base_estimator(ensemble)
        assert len(result) == 2
        assert result[0] is m1
        assert result[1] is m2

    def test_unwrap_stacked_ensemble(self):
        m1 = MagicMock()
        m2 = MagicMock()
        ensemble = StackedEnsemble(base_models=[m1, m2])
        result = _unwrap_base_estimator(ensemble)
        assert len(result) == 2


class TestComputeShapImportance:
    @patch("shap.TreeExplainer")
    def test_returns_all_features(self, mock_tree_explainer):
        n_features = 5
        X = pd.DataFrame(
            np.random.rand(20, n_features),
            columns=[f"f{i}" for i in range(n_features)],
        )
        model = MagicMock()

        mock_explainer_instance = MagicMock()
        mock_explainer_instance.shap_values.return_value = np.random.rand(10, n_features)
        mock_tree_explainer.return_value = mock_explainer_instance

        result = compute_shap_importance(model, X, max_samples=10)
        assert len(result) == n_features
        assert list(result.columns) == ["feature", "mean_abs_shap", "rank"]

    @patch("shap.TreeExplainer")
    def test_rankings_sorted_descending(self, mock_tree_explainer):
        n_features = 5
        X = pd.DataFrame(
            np.random.rand(20, n_features),
            columns=[f"f{i}" for i in range(n_features)],
        )
        model = MagicMock()

        shap_vals = np.array([[0.1, 0.5, 0.3, 0.01, 0.2]] * 20)
        mock_explainer_instance = MagicMock()
        mock_explainer_instance.shap_values.return_value = shap_vals
        mock_tree_explainer.return_value = mock_explainer_instance

        result = compute_shap_importance(model, X)
        importances = list(result["mean_abs_shap"])
        assert importances == sorted(importances, reverse=True)
        assert result.iloc[0]["rank"] == 1

    @patch("shap.TreeExplainer")
    def test_multiclass_shap_values(self, mock_tree_explainer):
        n_features = 3
        X = pd.DataFrame(
            np.random.rand(10, n_features),
            columns=[f"f{i}" for i in range(n_features)],
        )
        model = MagicMock()

        # Multi-class: list of arrays (one per class).
        shap_vals = [
            np.random.rand(10, n_features),
            np.random.rand(10, n_features),
            np.random.rand(10, n_features),
        ]
        mock_explainer_instance = MagicMock()
        mock_explainer_instance.shap_values.return_value = shap_vals
        mock_tree_explainer.return_value = mock_explainer_instance

        result = compute_shap_importance(model, X)
        assert len(result) == n_features


class TestSelectFeatures:
    def test_threshold_filter(self):
        df = _make_importance_df(10)
        selected = select_features(df, min_importance_threshold=0.05)
        assert all(
            df[df["feature"] == f]["mean_abs_shap"].iloc[0] >= 0.05
            for f in selected
        )

    def test_top_k(self):
        df = _make_importance_df(10)
        selected = select_features(df, min_importance_threshold=0.0, top_k=3)
        assert len(selected) == 3

    def test_both_threshold_and_top_k(self):
        df = _make_importance_df(10)
        selected = select_features(df, min_importance_threshold=0.05, top_k=2)
        assert len(selected) <= 2

    def test_all_features_above_threshold(self):
        df = _make_importance_df(5)
        selected = select_features(df, min_importance_threshold=0.0)
        assert len(selected) == 5
