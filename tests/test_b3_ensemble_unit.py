"""Tests for backend.ml.b3.ensemble — weighted average and stacked ensembles."""
import sys
from pathlib import Path

import numpy as np
import pytest
from sklearn.datasets import make_classification
from sklearn.tree import DecisionTreeClassifier

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.append(str(BASE_DIR))

from backend.ml.b3.ensemble import StackedEnsemble, WeightedAverageEnsemble


@pytest.fixture
def binary_data():
    X, y = make_classification(n_samples=100, n_features=10, random_state=42)
    return X, y


@pytest.fixture
def multiclass_data():
    X, y = make_classification(
        n_samples=150, n_features=10, n_classes=3,
        n_informative=6, random_state=42,
    )
    return X, y


# ---------------------------------------------------------------------------
# WeightedAverageEnsemble
# ---------------------------------------------------------------------------

class TestWeightedAverageEnsemble:
    def test_predict_proba_shape_binary(self, binary_data) -> None:
        X, y = binary_data
        models = [DecisionTreeClassifier(random_state=1), DecisionTreeClassifier(random_state=2)]
        ensemble = WeightedAverageEnsemble(models=models)
        ensemble.fit(X, y)

        proba = ensemble.predict_proba(X)
        assert proba.shape == (len(X), 2)

    def test_predict_proba_sums_to_one(self, binary_data) -> None:
        X, y = binary_data
        models = [DecisionTreeClassifier(random_state=1), DecisionTreeClassifier(random_state=2)]
        ensemble = WeightedAverageEnsemble(models=models)
        ensemble.fit(X, y)

        proba = ensemble.predict_proba(X)
        row_sums = proba.sum(axis=1)
        np.testing.assert_allclose(row_sums, 1.0, atol=1e-6)

    def test_predict_proba_shape_multiclass(self, multiclass_data) -> None:
        X, y = multiclass_data
        models = [DecisionTreeClassifier(random_state=1), DecisionTreeClassifier(random_state=2)]
        ensemble = WeightedAverageEnsemble(models=models)
        ensemble.fit(X, y)

        proba = ensemble.predict_proba(X)
        assert proba.shape == (len(X), 3)

    def test_custom_weights(self, binary_data) -> None:
        X, y = binary_data
        models = [DecisionTreeClassifier(random_state=1), DecisionTreeClassifier(random_state=2)]
        ensemble = WeightedAverageEnsemble(models=models, weights=[0.7, 0.3])
        ensemble.fit(X, y)

        proba = ensemble.predict_proba(X)
        assert proba.shape == (len(X), 2)
        # Weights normalized
        assert abs(sum(ensemble.weights) - 1.0) < 1e-9

    def test_predict_returns_labels(self, binary_data) -> None:
        X, y = binary_data
        models = [DecisionTreeClassifier(random_state=1), DecisionTreeClassifier(random_state=2)]
        ensemble = WeightedAverageEnsemble(models=models)
        ensemble.fit(X, y)

        preds = ensemble.predict(X)
        assert preds.shape == (len(X),)
        assert set(preds).issubset({0, 1})

    def test_serialization_roundtrip(self, binary_data) -> None:
        """Ensemble can be serialized and deserialized with joblib."""
        import tempfile
        from joblib import dump, load

        X, y = binary_data
        models = [DecisionTreeClassifier(random_state=1), DecisionTreeClassifier(random_state=2)]
        ensemble = WeightedAverageEnsemble(models=models)
        ensemble.fit(X, y)

        with tempfile.NamedTemporaryFile(suffix=".joblib") as f:
            dump(ensemble, f.name)
            loaded = load(f.name)
            proba_orig = ensemble.predict_proba(X)
            proba_loaded = loaded.predict_proba(X)
            np.testing.assert_allclose(proba_orig, proba_loaded)


# ---------------------------------------------------------------------------
# StackedEnsemble
# ---------------------------------------------------------------------------

class TestStackedEnsemble:
    def test_predict_proba_shape(self, binary_data) -> None:
        X, y = binary_data
        base_models = [DecisionTreeClassifier(random_state=1), DecisionTreeClassifier(random_state=2)]
        ensemble = StackedEnsemble(base_models=base_models)
        ensemble.fit(X, y)

        proba = ensemble.predict_proba(X)
        assert proba.shape == (len(X), 2)

    def test_predict_proba_sums_to_one(self, binary_data) -> None:
        X, y = binary_data
        base_models = [DecisionTreeClassifier(random_state=1), DecisionTreeClassifier(random_state=2)]
        ensemble = StackedEnsemble(base_models=base_models)
        ensemble.fit(X, y)

        proba = ensemble.predict_proba(X)
        row_sums = proba.sum(axis=1)
        np.testing.assert_allclose(row_sums, 1.0, atol=1e-6)

    def test_multiclass(self, multiclass_data) -> None:
        X, y = multiclass_data
        base_models = [DecisionTreeClassifier(random_state=1), DecisionTreeClassifier(random_state=2)]
        ensemble = StackedEnsemble(base_models=base_models)
        ensemble.fit(X, y)

        proba = ensemble.predict_proba(X)
        assert proba.shape == (len(X), 3)

    def test_serialization_roundtrip(self, binary_data) -> None:
        import tempfile
        from joblib import dump, load

        X, y = binary_data
        base_models = [DecisionTreeClassifier(random_state=1), DecisionTreeClassifier(random_state=2)]
        ensemble = StackedEnsemble(base_models=base_models)
        ensemble.fit(X, y)

        with tempfile.NamedTemporaryFile(suffix=".joblib") as f:
            dump(ensemble, f.name)
            loaded = load(f.name)
            proba_orig = ensemble.predict_proba(X)
            proba_loaded = loaded.predict_proba(X)
            np.testing.assert_allclose(proba_orig, proba_loaded)


# ---------------------------------------------------------------------------
# build_ensemble factory
# ---------------------------------------------------------------------------

class TestBuildEnsemble:
    def test_weighted_average_factory(self) -> None:
        from backend.ml.b3.ensemble import build_ensemble

        model = build_ensemble(
            market_id=5, seed=42, n_classes=2,
            method="weighted_average",
        )
        assert isinstance(model, WeightedAverageEnsemble)

    def test_stacked_factory(self) -> None:
        from backend.ml.b3.ensemble import build_ensemble

        model = build_ensemble(
            market_id=5, seed=42, n_classes=2,
            method="stacked",
        )
        assert isinstance(model, StackedEnsemble)

    def test_invalid_method_raises(self) -> None:
        from backend.ml.b3.ensemble import build_ensemble

        with pytest.raises(ValueError, match="Unknown ensemble method"):
            build_ensemble(market_id=5, seed=42, n_classes=2, method="invalid")

    def test_multiclass_factory(self) -> None:
        from backend.ml.b3.ensemble import build_ensemble

        model = build_ensemble(
            market_id=1, seed=42, n_classes=3,
            method="weighted_average",
        )
        assert isinstance(model, WeightedAverageEnsemble)
        assert len(model.models) == 2  # XGBoost + LightGBM
