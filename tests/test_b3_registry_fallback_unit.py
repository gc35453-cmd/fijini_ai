"""Tests for the multi-version model registry (newest B3 schema preferred, older B3 schemas as fallback)."""
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict
from unittest.mock import patch

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.append(str(BASE_DIR))

from backend.ml.b3.constants import (
    B3_V8_FEATURE_NAMES,
    B3_V8_SCHEMA_VERSION,
    FEATURE_NAMES as B3_FEATURE_NAMES,
    MARKET_CLASS_CONTRACTS,
    SCHEMA_VERSION as B3_SCHEMA_VERSION,
)
from backend.services.model_registry import ModelRegistry


class _FakeModel:
    """Minimal object with predict_proba for validation."""
    def predict_proba(self, X: Any) -> Any:
        return [[0.5, 0.3, 0.2]]


def _make_bundle(schema_version: str, market_id: int) -> Dict[str, Any]:
    """Create a valid bundle dict for testing."""
    feature_names = list(B3_V8_FEATURE_NAMES if schema_version == B3_V8_SCHEMA_VERSION else B3_FEATURE_NAMES)
    contract = MARKET_CLASS_CONTRACTS[market_id]
    return {
        "model": _FakeModel(),
        "metadata": {
            "schema_version": schema_version,
            "feature_names": feature_names,
            "class_order": list(contract["class_order"]),
            "label_to_int": dict(contract["label_to_int"]),
            "int_to_label": dict(contract["int_to_label"]),
        },
    }


class TestRegistryValidation:
    def test_b3_bundle_validates(self) -> None:
        registry = ModelRegistry()
        bundle = _make_bundle(B3_SCHEMA_VERSION, market_id=1)
        is_valid, error = registry._validate_bundle(1, bundle, B3_SCHEMA_VERSION)
        assert is_valid
        assert error == ""

    def test_wrong_schema_version_rejects(self) -> None:
        registry = ModelRegistry()
        bundle = _make_bundle(B3_SCHEMA_VERSION, market_id=1)
        is_valid, error = registry._validate_bundle(1, bundle, B3_V8_SCHEMA_VERSION)
        assert not is_valid

    def test_wrong_feature_names_rejects(self) -> None:
        registry = ModelRegistry()
        bundle = _make_bundle(B3_SCHEMA_VERSION, market_id=1)
        bundle["metadata"]["feature_names"] = ["wrong"]
        is_valid, error = registry._validate_bundle(1, bundle, B3_SCHEMA_VERSION)
        assert not is_valid

    def test_no_predict_proba_rejects(self) -> None:
        registry = ModelRegistry()
        bundle = _make_bundle(B3_SCHEMA_VERSION, market_id=1)
        bundle["model"] = "not a model"
        is_valid, error = registry._validate_bundle(1, bundle, B3_SCHEMA_VERSION)
        assert not is_valid


class TestRegistryFallback:
    def test_no_artifacts_returns_not_found(self) -> None:
        registry = ModelRegistry()
        with tempfile.TemporaryDirectory() as tmpdir:
            with patch.dict("os.environ", {"PAPERTRADE_B3_ARTIFACT_DIR": f"{tmpdir}/b3"}):
                registry.clear()
                bundle, error = registry.get_market_bundle(1)
                assert bundle is None
                assert error == "MODEL_NOT_FOUND"

    def test_loads_current_schema(self) -> None:
        registry = ModelRegistry()
        with tempfile.TemporaryDirectory() as tmpdir:
            b3_dir = Path(tmpdir) / "b3"
            b3_dir.mkdir()

            from joblib import dump
            dump(_make_bundle(B3_SCHEMA_VERSION, market_id=1), str(b3_dir / "market_1_bundle.joblib"))

            with patch.dict("os.environ", {"PAPERTRADE_B3_ARTIFACT_DIR": str(b3_dir)}):
                registry.clear()
                bundle, error = registry.get_market_bundle(1)
                assert bundle is not None
                assert error is None
                assert bundle["metadata"]["schema_version"] == B3_SCHEMA_VERSION

    def test_falls_back_to_older_b3_schema(self) -> None:
        """A bundle saved with an older B3 schema still loads via the version fallback."""
        registry = ModelRegistry()
        with tempfile.TemporaryDirectory() as tmpdir:
            b3_dir = Path(tmpdir) / "b3"
            b3_dir.mkdir()

            from joblib import dump
            dump(_make_bundle(B3_V8_SCHEMA_VERSION, market_id=1), str(b3_dir / "market_1_bundle.joblib"))

            with patch.dict("os.environ", {"PAPERTRADE_B3_ARTIFACT_DIR": str(b3_dir)}):
                registry.clear()
                bundle, error = registry.get_market_bundle(1)
                assert bundle is not None
                assert error is None
                assert bundle["metadata"]["schema_version"] == B3_V8_SCHEMA_VERSION

    def test_cache_works(self) -> None:
        registry = ModelRegistry()
        with tempfile.TemporaryDirectory() as tmpdir:
            b3_dir = Path(tmpdir) / "b3"
            b3_dir.mkdir()

            from joblib import dump
            dump(_make_bundle(B3_SCHEMA_VERSION, market_id=5), str(b3_dir / "market_5_bundle.joblib"))

            with patch.dict("os.environ", {"PAPERTRADE_B3_ARTIFACT_DIR": str(b3_dir)}):
                registry.clear()
                bundle1, _ = registry.get_market_bundle(5)
                bundle2, _ = registry.get_market_bundle(5)
                assert bundle1 is bundle2  # same object from cache

    def test_clear_resets_cache(self) -> None:
        registry = ModelRegistry()
        registry._cache[1] = {"bundle": {"fake": True}, "error_code": None}
        registry.clear()
        assert registry._cache == {}
