from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any, Dict, Mapping, Optional, Tuple, Union

from joblib import load

log = logging.getLogger(__name__)

from backend.ml.b2.constants import (
    FEATURE_NAMES as B2_FEATURE_NAMES,
    MARKET_CLASS_CONTRACTS as B2_MARKET_CLASS_CONTRACTS,
    SCHEMA_VERSION as B2_SCHEMA_VERSION,
)
from backend.ml.b3.constants import (
    B3_V1_FEATURE_NAMES,
    B3_V1_SCHEMA_VERSION,
    B3_V3_FEATURE_NAMES,
    B3_V3_SCHEMA_VERSION,
    B3_V4_FEATURE_NAMES,
    B3_V4_SCHEMA_VERSION,
    B3_V5_FEATURE_NAMES,
    B3_V5_SCHEMA_VERSION,
    B3_V6_FEATURE_NAMES,
    B3_V6_SCHEMA_VERSION,
    B3_V7_FEATURE_NAMES,
    B3_V7_SCHEMA_VERSION,
    B3_V8_FEATURE_NAMES,
    B3_V8_SCHEMA_VERSION,
    FEATURE_NAMES as B3_FEATURE_NAMES,
    MARKET_CLASS_CONTRACTS as B3_MARKET_CLASS_CONTRACTS,
    SCHEMA_VERSION as B3_SCHEMA_VERSION,
)

DEFAULT_B2_ARTIFACT_DIR = "ml_model/artifacts/b2"
DEFAULT_B3_ARTIFACT_DIR = "ml_model/artifacts/b3"

# Supported schema versions in priority order (try newest first).
_SCHEMA_CONFIGS = {
    B3_SCHEMA_VERSION: {
        "feature_names": B3_FEATURE_NAMES,
        "contracts": B3_MARKET_CLASS_CONTRACTS,
        "env_key": "PAPERTRADE_B3_ARTIFACT_DIR",
        "default_dir": DEFAULT_B3_ARTIFACT_DIR,
    },
    B3_V8_SCHEMA_VERSION: {
        "feature_names": B3_V8_FEATURE_NAMES,
        "contracts": B3_MARKET_CLASS_CONTRACTS,
        "env_key": "PAPERTRADE_B3_ARTIFACT_DIR",
        "default_dir": DEFAULT_B3_ARTIFACT_DIR,
    },
    B3_V7_SCHEMA_VERSION: {
        "feature_names": B3_V7_FEATURE_NAMES,
        "contracts": B3_MARKET_CLASS_CONTRACTS,
        "env_key": "PAPERTRADE_B3_ARTIFACT_DIR",
        "default_dir": DEFAULT_B3_ARTIFACT_DIR,
    },
    B3_V6_SCHEMA_VERSION: {
        "feature_names": B3_V6_FEATURE_NAMES,
        "contracts": B3_MARKET_CLASS_CONTRACTS,
        "env_key": "PAPERTRADE_B3_ARTIFACT_DIR",
        "default_dir": DEFAULT_B3_ARTIFACT_DIR,
    },
    B3_V5_SCHEMA_VERSION: {
        "feature_names": B3_V5_FEATURE_NAMES,
        "contracts": B3_MARKET_CLASS_CONTRACTS,
        "env_key": "PAPERTRADE_B3_ARTIFACT_DIR",
        "default_dir": DEFAULT_B3_ARTIFACT_DIR,
    },
    B3_V4_SCHEMA_VERSION: {
        "feature_names": B3_V4_FEATURE_NAMES,
        "contracts": B3_MARKET_CLASS_CONTRACTS,
        "env_key": "PAPERTRADE_B3_ARTIFACT_DIR",
        "default_dir": DEFAULT_B3_ARTIFACT_DIR,
    },
    B3_V3_SCHEMA_VERSION: {
        "feature_names": B3_V3_FEATURE_NAMES,
        "contracts": B3_MARKET_CLASS_CONTRACTS,
        "env_key": "PAPERTRADE_B3_ARTIFACT_DIR",
        "default_dir": DEFAULT_B3_ARTIFACT_DIR,
    },
    B3_V1_SCHEMA_VERSION: {
        "feature_names": B3_V1_FEATURE_NAMES,
        "contracts": B3_MARKET_CLASS_CONTRACTS,
        "env_key": "PAPERTRADE_B3_ARTIFACT_DIR",
        "default_dir": DEFAULT_B3_ARTIFACT_DIR,
    },
    B2_SCHEMA_VERSION: {
        "feature_names": B2_FEATURE_NAMES,
        "contracts": B2_MARKET_CLASS_CONTRACTS,
        "env_key": "PAPERTRADE_B2_ARTIFACT_DIR",
        "default_dir": DEFAULT_B2_ARTIFACT_DIR,
    },
}


class PapertradeB2ModelRegistry:
    def __init__(self) -> None:
        self._cache: Dict[Tuple[int, Optional[int], Optional[float]], Dict[str, Any]] = {}

    def clear(self) -> None:
        self._cache.clear()

    def _artifact_dir(self, schema_version: str) -> str:
        config = _SCHEMA_CONFIGS.get(schema_version)
        if config is None:
            return DEFAULT_B2_ARTIFACT_DIR
        return str(os.getenv(config["env_key"], config["default_dir"]))

    def _bundle_path(self, market_id: int, schema_version: str) -> Path:
        return Path(self._artifact_dir(schema_version)) / f"market_{int(market_id)}_bundle.joblib"

    def _validate_bundle(
        self, market_id: int, bundle: Any, schema_version: str
    ) -> Tuple[bool, str]:
        if not isinstance(bundle, Mapping):
            return False, "B2_MODEL_METADATA_INVALID"

        metadata = bundle.get("metadata")
        model = bundle.get("model")
        if not isinstance(metadata, Mapping) or model is None:
            return False, "B2_MODEL_METADATA_INVALID"

        if metadata.get("schema_version") != schema_version:
            return False, "B2_MODEL_METADATA_INVALID"

        config = _SCHEMA_CONFIGS.get(schema_version)
        if config is None:
            return False, "B2_MODEL_METADATA_INVALID"

        feature_names = list(metadata.get("feature_names") or [])
        schema_features = list(config["feature_names"])
        # Allow exact match OR a valid subset (SHAP-pruned models).
        if feature_names != schema_features:
            schema_set = set(schema_features)
            if not feature_names or not all(f in schema_set for f in feature_names):
                return False, "B2_MODEL_METADATA_INVALID"

        expected_contract = config["contracts"].get(int(market_id))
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

    def _try_load_version(
        self, market_id: int, schema_version: str
    ) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
        """Attempt to load and validate a bundle for a specific schema version."""
        bundle_path = self._bundle_path(market_id, schema_version)
        if not bundle_path.exists():
            return None, "B2_MODEL_NOT_FOUND"

        try:
            bundle = load(str(bundle_path))
        except Exception as exc:
            log.error(
                "Failed to load %s model for market %s from %s: %s",
                schema_version, market_id, bundle_path, exc,
            )
            return None, "B2_MODEL_LOAD_ERROR"

        is_valid, error_code = self._validate_bundle(market_id, bundle, schema_version)
        if not is_valid:
            log.warning(
                "%s model validation failed for market %s: %s",
                schema_version, market_id, error_code,
            )
            return None, error_code

        return {
            "model": bundle["model"],
            "metadata": dict(bundle["metadata"]),
        }, None

    def _try_load_league_model(
        self, market_id: int, league_id: int, schema_version: str
    ) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
        """Try loading a league-specific fine-tuned model."""
        config = _SCHEMA_CONFIGS.get(schema_version)
        if config is None:
            return None, "B2_MODEL_NOT_FOUND"
        base_dir = str(os.getenv(config["env_key"], config["default_dir"]))
        league_path = Path(base_dir) / f"b3_league_{league_id}" / f"market_{int(market_id)}_bundle.joblib"
        if not league_path.exists():
            return None, "B2_MODEL_NOT_FOUND"
        try:
            bundle = load(str(league_path))
        except Exception as exc:
            log.error("Failed to load league %s model for market %s: %s", league_id, market_id, exc)
            return None, "B2_MODEL_LOAD_ERROR"
        is_valid, error_code = self._validate_bundle(market_id, bundle, schema_version)
        if not is_valid:
            return None, error_code
        return {"model": bundle["model"], "metadata": dict(bundle["metadata"])}, None

    def _try_load_line_model(
        self, market_id: int, line: float, schema_version: str,
    ) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
        """Try loading a per-line model (e.g., market_5_line_15_bundle.joblib)."""
        config = _SCHEMA_CONFIGS.get(schema_version)
        if config is None:
            return None, "B2_MODEL_NOT_FOUND"
        base_dir = str(os.getenv(config["env_key"], config["default_dir"]))
        line_suffix = str(line).replace(".", "")
        line_path = Path(base_dir) / f"market_{market_id}_line_{line_suffix}_bundle.joblib"
        if not line_path.exists():
            return None, "B2_MODEL_NOT_FOUND"
        try:
            bundle = load(str(line_path))
        except Exception as exc:
            log.error("Failed to load line %s model for market %s: %s", line, market_id, exc)
            return None, "B2_MODEL_LOAD_ERROR"
        is_valid, error_code = self._validate_bundle(market_id, bundle, schema_version)
        if not is_valid:
            return None, error_code
        return {"model": bundle["model"], "metadata": dict(bundle["metadata"])}, None

    def get_market_bundle(
        self,
        market_id: int,
        league_id: Optional[int] = None,
        line: Optional[float] = None,
    ) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
        market_id = int(market_id)
        cache_key = (market_id, league_id, line)
        cached = self._cache.get(cache_key)
        if cached is not None:
            return cached.get("bundle"), cached.get("error_code")

        # If line provided, try line-specific model first.
        if line is not None:
            for schema_version in (B3_SCHEMA_VERSION, B3_V8_SCHEMA_VERSION, B3_V7_SCHEMA_VERSION, B3_V6_SCHEMA_VERSION, B3_V5_SCHEMA_VERSION, B3_V4_SCHEMA_VERSION, B3_V3_SCHEMA_VERSION, B3_V1_SCHEMA_VERSION):
                bundle, error_code = self._try_load_line_model(market_id, line, schema_version)
                if bundle is not None:
                    log.info("Loaded %s line_%s model for market %s", schema_version, line, market_id)
                    self._cache[cache_key] = {"bundle": bundle, "error_code": None}
                    return bundle, None
            # Line-specific not found — fall through to default model.

        # If league_id provided, try league-specific model first (B3 schema only).
        if league_id is not None:
            for schema_version in (B3_SCHEMA_VERSION, B3_V8_SCHEMA_VERSION, B3_V7_SCHEMA_VERSION, B3_V6_SCHEMA_VERSION, B3_V5_SCHEMA_VERSION, B3_V4_SCHEMA_VERSION, B3_V3_SCHEMA_VERSION, B3_V1_SCHEMA_VERSION):
                bundle, error_code = self._try_load_league_model(market_id, league_id, schema_version)
                if bundle is not None:
                    log.info("Loaded %s league_%s model for market %s", schema_version, league_id, market_id)
                    self._cache[cache_key] = {"bundle": bundle, "error_code": None}
                    return bundle, None

        # Fallback: try schema versions in priority order (b3 first, then b2 fallback).
        last_error = "B2_MODEL_NOT_FOUND"
        for schema_version in _SCHEMA_CONFIGS:
            bundle, error_code = self._try_load_version(market_id, schema_version)
            if bundle is not None:
                log.info(
                    "Loaded %s model for market %s",
                    schema_version, market_id,
                )
                self._cache[cache_key] = {"bundle": bundle, "error_code": None}
                return bundle, None
            # Preserve validation/load errors over generic not-found.
            if error_code and error_code != "B2_MODEL_NOT_FOUND":
                last_error = error_code

        # All versions failed — cache the most informative error.
        self._cache[cache_key] = {"bundle": None, "error_code": last_error}
        return None, last_error


_REGISTRY = PapertradeB2ModelRegistry()


def clear_registry_cache() -> None:
    _REGISTRY.clear()


def get_market_bundle(
    market_id: int,
    league_id: Optional[int] = None,
    line: Optional[float] = None,
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    return _REGISTRY.get_market_bundle(int(market_id), league_id=league_id, line=line)
