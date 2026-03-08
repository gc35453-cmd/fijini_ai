from datetime import datetime, timedelta, timezone
import re
import sys
from pathlib import Path

import pandas as pd
import pytest

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.append(str(BASE_DIR))

from backend.ml.b2.constants import FEATURE_NAMES
from backend.ml.b2.training import split_rows_chronologically, train_market_calibrated_model


_CUTOFF_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}Z$")


def _make_row(idx: int) -> dict:
    kickoff_dt = datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(days=idx)
    market1_cycle = ["home", "draw", "away"]
    market5_cycle = ["over", "under"]
    market8_cycle = ["yes", "no"]

    row = {
        "fixture_id": 1000 + idx,
        "kickoff_utc": kickoff_dt.isoformat().replace("+00:00", "Z"),
        "kickoff_utc_dt": kickoff_dt,
        "league_id": 78.0,
        "season": 2025.0,
        "label_market_1": market1_cycle[idx % len(market1_cycle)],
        "label_market_5": market5_cycle[idx % len(market5_cycle)],
        "label_market_8": market8_cycle[idx % len(market8_cycle)],
    }
    for feature_idx, feature_name in enumerate(FEATURE_NAMES):
        if feature_name == "league_id":
            row[feature_name] = 78.0
        elif feature_name == "season":
            row[feature_name] = 2025.0
        else:
            row[feature_name] = float((idx + 1) * (feature_idx + 1))
    return row


def _assert_cutoff_ref(value: object) -> None:
    if value is None:
        return
    assert isinstance(value, dict)
    assert set(value.keys()) == {"kickoff_utc", "fixture_id"}
    assert isinstance(value["kickoff_utc"], str)
    assert _CUTOFF_RE.match(value["kickoff_utc"])
    assert "+00:00" not in value["kickoff_utc"]
    assert isinstance(value["fixture_id"], int)


def _ordering_key(row: dict) -> tuple:
    return (row["kickoff_utc_dt"], int(row["fixture_id"]))


def test_market_training_uses_chronological_split_and_persists_cutoffs() -> None:
    rows = [_make_row(idx) for idx in range(40)]
    result = train_market_calibrated_model(rows, market_id=1, seed=42, calibration="sigmoid")

    assert result["status"] == "trained"
    metadata = result["metadata"]
    split = metadata["split"]

    assert metadata["calibration_cv"] == "frozen_2fold"
    assert metadata["calibration_method"] == "sigmoid"
    # 40 rows: floor(40*0.70)=28 train, floor(40*0.85)=34 calibrate_end, 6 calibrate, 6 test
    assert split["train_count"] == 28
    assert split["calibrate_count"] == 6
    assert split["test_count"] == 6

    _assert_cutoff_ref(split["train_end"])
    _assert_cutoff_ref(split["calibrate_end"])
    _assert_cutoff_ref(split["test_start"])

    assert len(split["groups"]) == 1
    group = split["groups"][0]
    _assert_cutoff_ref(group["train_end"])
    _assert_cutoff_ref(group["calibrate_end"])
    _assert_cutoff_ref(group["test_start"])
    assert split["train_end"] == group["train_end"]
    assert split["calibrate_end"] == group["calibrate_end"]
    assert split["test_start"] == group["test_start"]
    assert group["train_end"]["fixture_id"] == 1027
    assert group["calibrate_end"]["fixture_id"] == 1033
    assert group["test_start"]["fixture_id"] == 1034

    assert set(split["class_distribution"]["train"].keys()) == {"home", "draw", "away"}
    assert set(split["class_distribution"]["calibrate"].keys()) == {"home", "draw", "away"}
    assert set(split["class_distribution"]["test"].keys()) == {"home", "draw", "away"}
    assert metadata["metrics"]["log_loss"] >= 0.0
    assert metadata["metrics"]["brier_score"] >= 0.0


def test_market_training_binary_bundle_predicts_probability_shape() -> None:
    rows = [_make_row(idx) for idx in range(40)]
    result = train_market_calibrated_model(rows, market_id=5, seed=42, calibration="sigmoid")

    assert result["status"] == "trained"
    model = result["bundle"]["model"]
    metadata = result["metadata"]

    assert metadata["class_order"] == ["over", "under"]
    assert metadata["label_to_int"] == {"over": 0, "under": 1}

    X_one = pd.DataFrame(
        [{feature: float(rows[0][feature]) for feature in FEATURE_NAMES}],
        columns=FEATURE_NAMES,
    )
    proba = model.predict_proba(X_one)
    assert proba.shape == (1, 2)
    assert pytest.approx(float(proba[0][0]) + float(proba[0][1]), rel=1e-6) == 1.0


def test_split_rows_chronologically_has_strict_non_overlap_boundaries() -> None:
    rows = [_make_row(idx) for idx in range(15)]
    shuffled = list(reversed(rows))

    split = split_rows_chronologically(shuffled)
    train_rows = list(split["train_rows"])
    calibrate_rows = list(split["calibrate_rows"])
    test_rows = list(split["test_rows"])

    assert train_rows
    assert calibrate_rows
    assert test_rows
    assert max(_ordering_key(row) for row in train_rows) < min(_ordering_key(row) for row in calibrate_rows)
    assert max(_ordering_key(row) for row in calibrate_rows) < min(_ordering_key(row) for row in test_rows)


@pytest.mark.parametrize("n_rows", [1, 2])
def test_split_rows_chronologically_handles_small_n_without_index_errors(n_rows: int) -> None:
    rows = [_make_row(idx) for idx in range(n_rows)]

    split = split_rows_chronologically(rows)
    train_rows = list(split["train_rows"])
    calibrate_rows = list(split["calibrate_rows"])
    test_rows = list(split["test_rows"])

    assert len(train_rows) + len(calibrate_rows) + len(test_rows) == n_rows
