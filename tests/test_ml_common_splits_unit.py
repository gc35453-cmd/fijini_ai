from datetime import datetime, timedelta, timezone
import re
import sys
from pathlib import Path

import pytest

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.append(str(BASE_DIR))

from backend.ml.common.splits import _split_summary, split_rows_chronologically


_CUTOFF_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}Z$")


def _make_row(idx: int) -> dict:
    kickoff_dt = datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(days=idx)
    return {
        "fixture_id": 1000 + idx,
        "kickoff_utc": kickoff_dt.isoformat().replace("+00:00", "Z"),
        "kickoff_utc_dt": kickoff_dt,
        "league_id": 78.0,
        "season": 2025.0,
    }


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


def test_split_summary_counts_and_cutoffs_match_groups() -> None:
    split = _split_summary(split_rows_chronologically([_make_row(idx) for idx in range(40)]))

    # 40 rows: floor(40*0.70)=28 train, floor(40*0.85)=34 calibrate_end, 6 calibrate, 6 test
    assert split["train_count"] == 28
    assert split["calibrate_count"] == 6
    assert split["test_count"] == 6

    _assert_cutoff_ref(split["train_end"])
    _assert_cutoff_ref(split["calibrate_end"])
    _assert_cutoff_ref(split["test_start"])

    assert len(split["groups"]) == 1
    group = split["groups"][0]
    assert split["train_end"] == group["train_end"]
    assert split["calibrate_end"] == group["calibrate_end"]
    assert split["test_start"] == group["test_start"]
    assert group["train_end"]["fixture_id"] == 1027
    assert group["calibrate_end"]["fixture_id"] == 1033
    assert group["test_start"]["fixture_id"] == 1034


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
