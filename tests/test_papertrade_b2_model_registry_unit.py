import sys
from pathlib import Path

from joblib import dump

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.append(str(BASE_DIR))

from backend.ml.b2.constants import FEATURE_NAMES, MARKET_CLASS_CONTRACTS, SCHEMA_VERSION
from backend.services.papertrade_b2_model_registry import clear_registry_cache, get_market_bundle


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
            "last_n": 10,
        },
    }


def test_registry_rejects_schema_version_mismatch(tmp_path, monkeypatch) -> None:
    artifact_dir = tmp_path / "b2_artifacts"
    artifact_dir.mkdir(parents=True, exist_ok=True)
    bundle = _base_bundle(5)
    bundle["metadata"]["schema_version"] = "bad_schema"
    dump(bundle, artifact_dir / "market_5_bundle.joblib")

    monkeypatch.setenv("PAPERTRADE_B2_ARTIFACT_DIR", str(artifact_dir))
    monkeypatch.setenv("PAPERTRADE_B3_ARTIFACT_DIR", str(tmp_path / "no_b3"))
    clear_registry_cache()
    loaded, error = get_market_bundle(5)

    assert loaded is None
    assert error == "B2_MODEL_METADATA_INVALID"


def test_registry_rejects_class_mapping_mismatch(tmp_path, monkeypatch) -> None:
    artifact_dir = tmp_path / "b2_artifacts"
    artifact_dir.mkdir(parents=True, exist_ok=True)
    bundle = _base_bundle(8)
    bundle["metadata"]["label_to_int"] = {"yes": 1, "no": 0}
    dump(bundle, artifact_dir / "market_8_bundle.joblib")

    monkeypatch.setenv("PAPERTRADE_B2_ARTIFACT_DIR", str(artifact_dir))
    monkeypatch.setenv("PAPERTRADE_B3_ARTIFACT_DIR", str(tmp_path / "no_b3"))
    clear_registry_cache()
    loaded, error = get_market_bundle(8)

    assert loaded is None
    assert error == "B2_MODEL_METADATA_INVALID"


def test_registry_rejects_unknown_feature_names(tmp_path, monkeypatch) -> None:
    """Bundle with feature names not in any schema is rejected."""
    artifact_dir = tmp_path / "b2_artifacts"
    artifact_dir.mkdir(parents=True, exist_ok=True)
    bundle = _base_bundle(5)
    bundle["metadata"]["feature_names"] = ["totally_fake_feature", "another_fake"]
    dump(bundle, artifact_dir / "market_5_bundle.joblib")

    monkeypatch.setenv("PAPERTRADE_B2_ARTIFACT_DIR", str(artifact_dir))
    monkeypatch.setenv("PAPERTRADE_B3_ARTIFACT_DIR", str(tmp_path / "no_b3"))
    clear_registry_cache()
    loaded, error = get_market_bundle(5)

    assert loaded is None
    assert error == "B2_MODEL_METADATA_INVALID"
