"""Tests for backend.ml.b3.hyperparam_search — Optuna objective and search."""
from datetime import datetime, timedelta, timezone
import sys
from pathlib import Path

import pytest

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.append(str(BASE_DIR))

from backend.ml.b3.constants import FEATURE_NAMES
from backend.ml.b3.hyperparam_search import run_search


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


def test_search_with_tiny_data_binary_market() -> None:
    """Optuna search runs on tiny data and returns valid result for market 5."""
    rows = [_make_row(i) for i in range(30)]
    result = run_search(rows, market_id=5, seed=42, n_trials=3)

    assert result["market_id"] == 5
    assert result["status"] == "completed"
    assert result["n_trials"] == 3
    assert result["best_params"] is not None
    assert "n_estimators" in result["best_params"]
    assert "max_depth" in result["best_params"]
    assert "learning_rate" in result["best_params"]
    assert result["best_value"] > 0.0


def test_search_with_tiny_data_multiclass_market() -> None:
    """Optuna search runs on tiny data for market 1 (3-class)."""
    rows = [_make_row(i) for i in range(30)]
    result = run_search(rows, market_id=1, seed=42, n_trials=3)

    assert result["market_id"] == 1
    assert result["status"] == "completed"
    assert result["best_params"] is not None


def test_search_insufficient_data() -> None:
    """With too few rows, search returns skipped."""
    rows = [_make_row(i) for i in range(3)]
    result = run_search(rows, market_id=5, seed=42, n_trials=2)
    # With only 3 rows, splits will be empty
    assert result["status"] == "skipped"
    assert result["best_params"] is None


def test_search_filters_none_labels_for_market_45() -> None:
    """run_search filters out rows with None labels for M45/M80 and still completes."""
    rows = [_make_row(i) for i in range(60)]
    # Add M45/M80 labels: some None (missing stats), some valid
    for i, r in enumerate(rows):
        r["label_market_45"] = ["over", "under", None][i % 3]
        r["label_market_80"] = ["over", "under", None][i % 3]
    result = run_search(rows, market_id=45, seed=42, n_trials=3)
    assert result["status"] == "completed"
    assert result["best_params"] is not None


def test_search_skips_all_none_labels() -> None:
    """run_search returns skipped when all labels are None."""
    rows = [_make_row(i) for i in range(30)]
    for r in rows:
        r["label_market_45"] = None
    result = run_search(rows, market_id=45, seed=42, n_trials=3)
    assert result["status"] == "skipped"
    assert result["reason"] == "NO_LABELED_ROWS"


def test_search_params_within_bounds() -> None:
    """Best params should be within the defined search space."""
    rows = [_make_row(i) for i in range(30)]
    result = run_search(rows, market_id=8, seed=42, n_trials=5)

    if result["status"] == "completed":
        params = result["best_params"]
        assert 100 <= params["n_estimators"] <= 500
        assert 3 <= params["max_depth"] <= 8
        assert 0.01 <= params["learning_rate"] <= 0.2
        assert 0.6 <= params["subsample"] <= 1.0
        assert 0.5 <= params["colsample_bytree"] <= 1.0
        assert 1 <= params["min_child_weight"] <= 10
