import json
import re
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pytest

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.append(str(BASE_DIR))

from backend.ml.train_b2_models import (
    _json_dump,
    _persist_training_outputs,
    ensure_existing_sqlite_db_path,
    open_readonly_sqlite,
)


CUTOFF_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}Z$")


def _tmp_candidates(root: Path, *, target_name: str = "run_manifest.json") -> list[Path]:
    return sorted(
        [
            path
            for path in root.iterdir()
            if path.is_file() and path.name.startswith(f"{target_name}.") and path.name.endswith(".tmp")
        ]
    )


def _assert_cutoff_ref(value: object) -> None:
    if value is None:
        return
    assert isinstance(value, dict)
    assert set(value.keys()) == {"kickoff_utc", "fixture_id"}
    assert isinstance(value["kickoff_utc"], str)
    assert CUTOFF_RE.match(value["kickoff_utc"])
    assert "+00:00" not in value["kickoff_utc"]
    assert isinstance(value["fixture_id"], int)


_FORBIDDEN_RAW_SPLIT_ROW_KEYS = {"train_rows", "calibrate_rows", "test_rows"}


def _assert_no_raw_split_row_keys(value: object) -> None:
    if isinstance(value, dict):
        for key, nested in value.items():
            if isinstance(key, str):
                assert key not in _FORBIDDEN_RAW_SPLIT_ROW_KEYS
            _assert_no_raw_split_row_keys(nested)
        return
    if isinstance(value, list):
        for nested in value:
            _assert_no_raw_split_row_keys(nested)


def _assert_no_list_of_dicts(value: object) -> None:
    if isinstance(value, dict):
        for nested in value.values():
            _assert_no_list_of_dicts(nested)
        return
    if isinstance(value, list):
        assert all(not isinstance(item, dict) for item in value)
        for nested in value:
            _assert_no_list_of_dicts(nested)


def _load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _fake_manifest() -> dict:
    return {
        "version": "b2_v1",
        "seed": 42,
        "params": {
            "calibration": "sigmoid",
            "last_n": 10,
            "split_strategy": "chronological_70_15_15_per_competition",
            "split_sort_key": ["kickoff_utc_dt", "fixture_id"],
            "db_path": "db.sqlite",
            "league_id": 78,
            "season": 2025,
            "artifact_dir": "unused",
        },
        "excluded_kickoff_null_count": 0,
        "excluded_kickoff_unparsable_count": 0,
        "dataset": {
            "total_candidate_rows": 20,
            "used_rows": 20,
            "feature_names": ["league_id", "season"],
        },
        "markets": {
            "1": {
                "status": "trained",
                "market_id": 1,
                "metadata": {
                    "schema_version": "b2_v1",
                    "market_id": 1,
                    "feature_names": ["league_id", "season"],
                    "class_order": ["home", "draw", "away"],
                    "label_to_int": {"home": 0, "draw": 1, "away": 2},
                    "int_to_label": {"0": "home", "1": "draw", "2": "away"},
                    "seed": 42,
                    "last_n": 10,
                    "calibration_method": "sigmoid",
                    "calibration_cv": "prefit",
                    "split_strategy": "chronological_70_15_15_per_competition",
                    "split_sort_key": ["kickoff_utc_dt", "fixture_id"],
                    "split": {
                        "n_rows_total": 20,
                        "n_train": 14,
                        "n_calibrate": 3,
                        "n_test": 3,
                        "train_end": {"kickoff_utc": "2026-02-14T03:46:16+00:00", "fixture_id": 1013},
                        "calibrate_end": {
                            "kickoff_utc": datetime(2026, 2, 15, 3, 46, 16, 366571, tzinfo=timezone.utc),
                            "fixture_id": 1016,
                        },
                        "test_start": {"kickoff_utc": "2026-02-16T03:46:16Z", "fixture_id": 1017},
                        "groups": [
                            {
                                "league_id": 78,
                                "season": 2025,
                                "train_end": {"kickoff_utc": "2026-02-14T03:46:16+00:00", "fixture_id": 1013},
                                "calibrate_end": {
                                    "kickoff_utc": "2026-02-15T03:46:16.366571+00:00",
                                    "fixture_id": 1016,
                                },
                                "test_start": {"kickoff_utc": "2026-02-16T03:46:16Z", "fixture_id": 1017},
                                "train_count": 14,
                                "calibrate_count": 3,
                                "test_count": 3,
                                "total_count": 20,
                            }
                        ],
                        "class_counts_train": {"home": np.int64(5), "draw": np.int64(4), "away": np.int64(5)},
                        "class_counts_calibrate": {"home": 1, "draw": 1, "away": 1},
                        "class_counts_test": {"home": 1, "draw": 1, "away": 1},
                    },
                    "metrics": {"log_loss": np.float64(0.123), "brier_score": np.float64(0.234)},
                },
                "bundle": {"model": {"kind": "dummy"}, "metadata": {"schema_version": "b2_v1"}},
            },
            "5": {
                "status": "skipped",
                "market_id": 5,
                "skip_reason": "EMPTY_TRAIN_SPLIT",
                "metadata": {
                    "split": {
                        "train_count": 0,
                        "calibrate_count": 0,
                        "test_count": 2,
                        "train_end": None,
                        "calibrate_end": None,
                        "test_start": {"kickoff_utc": "2026-02-20T01:02:03+00:00", "fixture_id": "5001"},
                        "class_distribution": {
                            "train": {"over": 0, "under": 0},
                            "calibrate": {"over": 0, "under": 0},
                            "test": {"over": 1, "under": 1},
                        },
                        "train_rows": [{"fixture_id": 1}],
                        "calibrate_rows": [],
                        "test_rows": [{"fixture_id": 2}],
                    }
                },
            },
        },
    }


def test_missing_db_path_fails_fast_and_does_not_create_file(tmp_path) -> None:
    missing = tmp_path / "missing_b2_train.db"
    assert not missing.exists()

    with pytest.raises(FileNotFoundError):
        ensure_existing_sqlite_db_path(str(missing))

    assert not missing.exists()


def test_readonly_sqlite_connection_rejects_writes(tmp_path) -> None:
    db_path = tmp_path / "readonly_train.db"
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE fixtures_results (
                fixture_id INTEGER PRIMARY KEY,
                league_id INTEGER NOT NULL,
                season INTEGER NOT NULL,
                kickoff_utc TEXT,
                home_team TEXT,
                away_team TEXT,
                status TEXT,
                goals_home INTEGER,
                goals_away INTEGER
            )
            """
        )
        conn.commit()

    resolved = ensure_existing_sqlite_db_path(str(db_path))
    with open_readonly_sqlite(resolved) as conn:
        count = conn.execute("SELECT COUNT(*) FROM fixtures_results").fetchone()[0]
        assert count == 0
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("CREATE TABLE should_fail (id INTEGER PRIMARY KEY)")


def test_json_dump_atomic_failure_keeps_manifest_and_cleans_tmp_files(tmp_path) -> None:
    manifest_path = tmp_path / "run_manifest.json"
    baseline_payload = {"ok": {"value": 1}}
    _json_dump(manifest_path, baseline_payload)
    baseline_bytes = manifest_path.read_bytes()
    baseline_loaded = _load_json(manifest_path)

    class Unsupported:
        pass

    with pytest.raises(TypeError):
        _json_dump(manifest_path, {"broken": Unsupported()})

    assert _tmp_candidates(tmp_path, target_name="run_manifest.json") == []
    assert manifest_path.exists()
    assert manifest_path.read_bytes() == baseline_bytes
    assert _load_json(manifest_path) == baseline_loaded


def test_json_dump_rejects_nan_and_cleans_tmp_files(tmp_path) -> None:
    manifest_path = tmp_path / "run_manifest.json"
    baseline_payload = {"ok": {"value": 2}}
    _json_dump(manifest_path, baseline_payload)
    baseline_bytes = manifest_path.read_bytes()
    baseline_loaded = _load_json(manifest_path)

    with pytest.raises(ValueError):
        _json_dump(manifest_path, {"metric": float("nan")})

    assert _tmp_candidates(tmp_path, target_name="run_manifest.json") == []
    assert manifest_path.exists()
    assert manifest_path.read_bytes() == baseline_bytes
    assert _load_json(manifest_path) == baseline_loaded


def test_persist_outputs_enforces_cutoffref_shape_in_manifest_and_metadata(tmp_path) -> None:
    persisted = _persist_training_outputs(str(tmp_path), _fake_manifest())
    manifest_path = Path(persisted["manifest_path"])
    run_manifest = _load_json(manifest_path)

    trained_market = run_manifest["markets"]["1"]
    trained_split = trained_market["metadata"]["split"]
    for field in ("train_end", "calibrate_end", "test_start"):
        _assert_cutoff_ref(trained_split[field])

    bundle_path_str = trained_market["bundle_path"]
    metadata_path_str = trained_market["metadata_path"]
    assert isinstance(bundle_path_str, str)
    assert bundle_path_str.endswith("market_1_bundle.joblib")
    assert Path(bundle_path_str).exists()
    assert isinstance(metadata_path_str, str)
    assert metadata_path_str.endswith("market_1_metadata.json")
    assert Path(metadata_path_str).exists()

    assert trained_split["groups"]
    for field in ("train_end", "calibrate_end", "test_start"):
        _assert_cutoff_ref(trained_split["groups"][0][field])
        assert trained_split["groups"][0][field] == trained_split[field]

    metadata_path = Path(run_manifest["artifacts"]["1"]["metadata_path"])
    metadata_saved = _load_json(metadata_path)
    metadata_split = metadata_saved["split"]
    for field in ("train_end", "calibrate_end", "test_start"):
        _assert_cutoff_ref(metadata_split[field])
        assert metadata_split[field] == trained_split[field]


def test_persist_outputs_skipped_market_summary_has_no_rows_or_list_of_dicts(tmp_path) -> None:
    persisted = _persist_training_outputs(str(tmp_path), _fake_manifest())
    run_manifest = _load_json(Path(persisted["manifest_path"]))
    skipped = run_manifest["markets"]["5"]

    assert skipped["status"] == "skipped"
    assert skipped["trained"] is False
    assert skipped["skip_reason"] == "EMPTY_TRAIN_SPLIT"
    _assert_cutoff_ref(skipped["train_end"])
    _assert_cutoff_ref(skipped["calibrate_end"])
    _assert_cutoff_ref(skipped["test_start"])
    _assert_no_raw_split_row_keys(skipped)
    _assert_no_list_of_dicts(skipped)


def test_persist_rejects_numpy_scalars_until_converted_to_builtin_numbers(tmp_path) -> None:
    manifest = _fake_manifest()
    manifest["dataset"]["used_rows"] = np.int64(20)

    with pytest.raises(TypeError):
        _persist_training_outputs(str(tmp_path), manifest)

    manifest["dataset"]["used_rows"] = int(manifest["dataset"]["used_rows"])
    persisted = _persist_training_outputs(str(tmp_path), manifest)
    saved = _load_json(Path(persisted["manifest_path"]))
    assert saved["dataset"]["used_rows"] == 20
    assert isinstance(saved["dataset"]["used_rows"], int)
