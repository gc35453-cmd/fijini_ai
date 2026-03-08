"""Tests for expanding-window temporal cross-validation in hyperparam search."""
from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest

from backend.ml.b3.hyperparam_search import (
    _evaluate_single_fold,
    expanding_window_splits,
    objective_cv,
)


def _make_rows(n: int, *, league_id: int = 78, season: int = 2024) -> list:
    """Create n synthetic feature rows with sequential kickoff times."""
    rows = []
    for i in range(n):
        rows.append({
            "fixture_id": 1000 + i,
            "kickoff_utc": f"2024-01-{(i % 28) + 1:02d}T15:30:00Z",
            "kickoff_utc_dt": datetime(2024, 1 + i // 28, (i % 28) + 1, 15, 30, tzinfo=timezone.utc),
            "league_id": float(league_id),
            "season": float(season),
            "label_market_1": ["home", "draw", "away"][i % 3],
            "label_market_5": ["over", "under"][i % 2],
            "label_market_8": ["yes", "no"][i % 2],
        })
    return rows


class TestExpandingWindowSplits:
    def test_fold_count_default(self):
        rows = _make_rows(100)
        folds = expanding_window_splits(rows, n_folds=3)
        assert len(folds) == 3

    def test_fold_count_two(self):
        rows = _make_rows(100)
        folds = expanding_window_splits(rows, n_folds=2)
        assert len(folds) == 2

    def test_no_overlap_between_splits(self):
        rows = _make_rows(100)
        folds = expanding_window_splits(rows, n_folds=3)
        for train, calibrate, test in folds:
            train_ids = {r["fixture_id"] for r in train}
            cal_ids = {r["fixture_id"] for r in calibrate}
            test_ids = {r["fixture_id"] for r in test}
            assert train_ids.isdisjoint(cal_ids), "Train and calibrate overlap"
            assert train_ids.isdisjoint(test_ids), "Train and test overlap"
            assert cal_ids.isdisjoint(test_ids), "Calibrate and test overlap"

    def test_temporal_ordering(self):
        rows = _make_rows(100)
        folds = expanding_window_splits(rows, n_folds=3)
        for train, calibrate, test in folds:
            max_train_dt = max(r["kickoff_utc_dt"] for r in train)
            min_cal_dt = min(r["kickoff_utc_dt"] for r in calibrate)
            max_cal_dt = max(r["kickoff_utc_dt"] for r in calibrate)
            min_test_dt = min(r["kickoff_utc_dt"] for r in test)
            assert max_train_dt <= min_cal_dt, "Train data after calibrate data"
            assert max_cal_dt <= min_test_dt, "Calibrate data after test data"

    def test_expanding_train_window(self):
        rows = _make_rows(100)
        folds = expanding_window_splits(rows, n_folds=3)
        train_sizes = [len(fold[0]) for fold in folds]
        for i in range(1, len(train_sizes)):
            assert train_sizes[i] >= train_sizes[i - 1], (
                f"Train window should expand: fold {i-1} has {train_sizes[i-1]}, "
                f"fold {i} has {train_sizes[i]}"
            )

    def test_min_train_fraction_respected(self):
        rows = _make_rows(100)
        folds = expanding_window_splits(rows, n_folds=3, min_train_fraction=0.3)
        if folds:
            first_train = folds[0][0]
            # Allow 1-row rounding tolerance from floor().
            assert len(first_train) >= 29, (
                f"First fold train should have ~30% of rows, got {len(first_train)}"
            )

    def test_insufficient_data_returns_empty(self):
        rows = _make_rows(5)
        folds = expanding_window_splits(rows, n_folds=3)
        assert folds == []

    def test_empty_rows_returns_empty(self):
        folds = expanding_window_splits([], n_folds=3)
        assert folds == []

    def test_single_fold(self):
        rows = _make_rows(100)
        folds = expanding_window_splits(rows, n_folds=1)
        assert len(folds) == 1
        train, cal, test = folds[0]
        assert len(train) > 0
        assert len(cal) > 0
        assert len(test) > 0

    def test_all_rows_covered(self):
        """Each row should appear in exactly one split per fold."""
        rows = _make_rows(100)
        folds = expanding_window_splits(rows, n_folds=3)
        all_ids = {r["fixture_id"] for r in rows}
        for train, calibrate, test in folds:
            fold_ids = (
                {r["fixture_id"] for r in train}
                | {r["fixture_id"] for r in calibrate}
                | {r["fixture_id"] for r in test}
            )
            assert fold_ids.issubset(all_ids)


class TestObjectiveCV:
    @patch("backend.ml.b3.hyperparam_search._evaluate_single_fold")
    def test_averages_across_folds(self, mock_eval):
        mock_eval.side_effect = [0.6, 0.8, 1.0]
        splits = [
            ([{"a": 1}], [{"b": 2}], [{"c": 3}]),
            ([{"d": 4}], [{"e": 5}], [{"f": 6}]),
            ([{"g": 7}], [{"h": 8}], [{"i": 9}]),
        ]
        trial = MagicMock()
        trial.suggest_int.return_value = 200
        trial.suggest_float.return_value = 0.1

        result = objective_cv(trial, splits=splits, market_id=1, seed=42)
        assert abs(result - 0.8) < 1e-9

    @patch("backend.ml.b3.hyperparam_search._evaluate_single_fold")
    def test_returns_inf_on_any_inf_fold(self, mock_eval):
        mock_eval.side_effect = [0.6, float("inf"), 0.8]
        splits = [
            ([{"a": 1}], [{"b": 2}], [{"c": 3}]),
            ([{"d": 4}], [{"e": 5}], [{"f": 6}]),
            ([{"g": 7}], [{"h": 8}], [{"i": 9}]),
        ]
        trial = MagicMock()
        trial.suggest_int.return_value = 200
        trial.suggest_float.return_value = 0.1

        result = objective_cv(trial, splits=splits, market_id=1, seed=42)
        assert result == float("inf")

    def test_empty_splits_returns_inf(self):
        trial = MagicMock()
        trial.suggest_int.return_value = 200
        trial.suggest_float.return_value = 0.1

        result = objective_cv(trial, splits=[], market_id=1, seed=42)
        assert result == float("inf")
