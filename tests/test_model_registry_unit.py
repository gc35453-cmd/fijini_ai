import sys
from pathlib import Path

from joblib import dump

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.append(str(BASE_DIR))

from backend.ml.b3.constants import FEATURE_NAMES, MARKET_CLASS_CONTRACTS, SCHEMA_VERSION
from backend.services.model_registry import clear_registry_cache, get_market_bundle


class DummyModel:
    def predict_proba(self, X):
        return [[0.5, 0.5]]


def _base_bundle(market_id: int) -> dict:
    contract = MARKET_CLASS_CONTRACTS[int(market_id)]
    return {
        "model": DummyModel(),
        "metadata": {
            "schema_version": SCHEMA_VERSION,
            "feature_names": list(FEATURE_NAMES),
            "class_order": list(contract["class_order"]),
            "label_to_int": dict(contract["label_to_int"]),
            "int_to_label": dict(contract["int_to_label"]),
        },
    }


def _load_from(tmp_path, monkeypatch, market_id: int, bundle: dict):
    artifact_dir = tmp_path / "artifacts"
    artifact_dir.mkdir(parents=True, exist_ok=True)
    dump(bundle, artifact_dir / f"market_{market_id}_bundle.joblib")
    monkeypatch.setenv("PAPERTRADE_B3_ARTIFACT_DIR", str(artifact_dir))
    clear_registry_cache()
    return get_market_bundle(market_id)


def test_registry_loads_valid_bundle(tmp_path, monkeypatch) -> None:
    loaded, error = _load_from(tmp_path, monkeypatch, 5, _base_bundle(5))

    assert error is None
    assert loaded["metadata"]["schema_version"] == SCHEMA_VERSION


def test_registry_rejects_schema_version_mismatch(tmp_path, monkeypatch) -> None:
    bundle = _base_bundle(5)
    bundle["metadata"]["schema_version"] = "bad_schema"
    loaded, error = _load_from(tmp_path, monkeypatch, 5, bundle)

    assert loaded is None
    assert error == "MODEL_METADATA_INVALID"


def test_registry_rejects_class_mapping_mismatch(tmp_path, monkeypatch) -> None:
    bundle = _base_bundle(8)
    bundle["metadata"]["label_to_int"] = {"yes": 1, "no": 0}
    loaded, error = _load_from(tmp_path, monkeypatch, 8, bundle)

    assert loaded is None
    assert error == "MODEL_METADATA_INVALID"


def test_registry_rejects_unknown_feature_names(tmp_path, monkeypatch) -> None:
    """Bundle with feature names not in any schema is rejected."""
    bundle = _base_bundle(5)
    bundle["metadata"]["feature_names"] = ["totally_fake_feature", "another_fake"]
    loaded, error = _load_from(tmp_path, monkeypatch, 5, bundle)

    assert loaded is None
    assert error == "MODEL_METADATA_INVALID"


def test_registry_reports_not_found_without_bundle(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("PAPERTRADE_B3_ARTIFACT_DIR", str(tmp_path / "empty"))
    clear_registry_cache()
    loaded, error = get_market_bundle(1)

    assert loaded is None
    assert error == "MODEL_NOT_FOUND"
