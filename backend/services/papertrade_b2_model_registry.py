from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any, Dict, Mapping, Optional, Tuple

from joblib import load

log = logging.getLogger(__name__)

from backend.ml.b2.constants import FEATURE_NAMES, MARKET_CLASS_CONTRACTS, SCHEMA_VERSION

DEFAULT_B2_ARTIFACT_DIR = "ml_model/artifacts/b2"


class PapertradeB2ModelRegistry:
    def __init__(self) -> None:
        self._cache: Dict[int, Dict[str, Any]] = {}

    def clear(self) -> None:
        self._cache.clear()

    def _artifact_dir(self) -> str:
        return str(os.getenv("PAPERTRADE_B2_ARTIFACT_DIR", DEFAULT_B2_ARTIFACT_DIR))

    def _bundle_path(self, market_id: int) -> Path:
        return Path(self._artifact_dir()) / f"market_{int(market_id)}_bundle.joblib"

    def _validate_bundle(self, market_id: int, bundle: Any) -> Tuple[bool, str]:
        if not isinstance(bundle, Mapping):
            return False, "B2_MODEL_METADATA_INVALID"

        metadata = bundle.get("metadata")
        model = bundle.get("model")
        if not isinstance(metadata, Mapping) or model is None:
            return False, "B2_MODEL_METADATA_INVALID"

        if metadata.get("schema_version") != SCHEMA_VERSION:
            return False, "B2_MODEL_METADATA_INVALID"

        feature_names = metadata.get("feature_names")
        if list(feature_names or []) != list(FEATURE_NAMES):
            return False, "B2_MODEL_METADATA_INVALID"

        expected_contract = MARKET_CLASS_CONTRACTS.get(int(market_id))
        if expected_contract is None:
            return False, "B2_MODEL_METADATA_INVALID"

        if list(metadata.get("class_order") or []) != list(expected_contract["class_order"]):
            return False, "B2_MODEL_METADATA_INVALID"
        if dict(metadata.get("label_to_int") or {}) != dict(expected_contract["label_to_int"]):
            return False, "B2_MODEL_METADATA_INVALID"
        if dict(metadata.get("int_to_label") or {}) != dict(expected_contract["int_to_label"]):
            return False, "B2_MODEL_METADATA_INVALID"
        if not callable(getattr(model, "predict_proba", None)):
            return False, "B2_MODEL_METADATA_INVALID"
        return True, ""

    def get_market_bundle(self, market_id: int) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
        market_id = int(market_id)
        cached = self._cache.get(market_id)
        if cached is not None:
            return cached.get("bundle"), cached.get("error_code")

        bundle_path = self._bundle_path(market_id)
        if not bundle_path.exists():
            self._cache[market_id] = {"bundle": None, "error_code": "B2_MODEL_NOT_FOUND"}
            return None, "B2_MODEL_NOT_FOUND"

        try:
            bundle = load(str(bundle_path))
        except Exception as exc:
            log.error("Failed to load B2 model for market %s from %s: %s", market_id, bundle_path, exc)
            self._cache[market_id] = {"bundle": None, "error_code": "B2_MODEL_LOAD_ERROR"}
            return None, "B2_MODEL_LOAD_ERROR"

        is_valid, error_code = self._validate_bundle(market_id, bundle)
        if not is_valid:
            log.warning("B2 model validation failed for market %s: %s", market_id, error_code)
            self._cache[market_id] = {"bundle": None, "error_code": error_code}
            return None, error_code

        payload = {
            "model": bundle["model"],
            "metadata": dict(bundle["metadata"]),
        }
        self._cache[market_id] = {"bundle": payload, "error_code": None}
        return payload, None


_REGISTRY = PapertradeB2ModelRegistry()


def clear_registry_cache() -> None:
    _REGISTRY.clear()


def get_market_bundle(market_id: int) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    return _REGISTRY.get_market_bundle(int(market_id))

