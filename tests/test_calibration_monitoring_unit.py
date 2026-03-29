"""Tests for calibration drift monitoring in pipeline alerts."""
from __future__ import annotations

import sqlite3
from datetime import date, timedelta
from typing import List, Tuple

import pytest

from backend.services.pipeline_alerts_service import (
    ALERT_TYPE_CALIBRATION_DRIFT,
    check_calibration_drift,
    compute_calibration_metrics,
)


def _recent_date() -> str:
    """Return a date string within the default lookback window."""
    return (date.today() - timedelta(days=5)).isoformat()


def _make_predictions(n: int, prob: float = 0.5, win_rate: float = 0.5) -> List[Tuple[float, int]]:
    """Generate n synthetic (predicted_prob, outcome) pairs."""
    preds = []
    for i in range(n):
        outcome = 1 if (i / n) < win_rate else 0
        preds.append((prob, outcome))
    return preds


class TestComputeCalibrationMetrics:
    def test_empty_predictions(self):
        result = compute_calibration_metrics([])
        assert result["n_samples"] == 0
        assert result["brier_score"] is None
        assert result["log_loss"] is None
        assert result["ece"] is None

    def test_perfect_predictions(self):
        preds = [(1.0, 1), (0.0, 0), (1.0, 1), (0.0, 0)]
        result = compute_calibration_metrics(preds)
        assert result["n_samples"] == 4
        assert result["brier_score"] < 0.001
        assert result["ece"] < 0.01

    def test_worst_predictions(self):
        preds = [(0.0, 1), (1.0, 0), (0.0, 1), (1.0, 0)]
        result = compute_calibration_metrics(preds)
        assert result["n_samples"] == 4
        assert result["brier_score"] > 0.9

    def test_known_brier_value(self):
        # All predictions 0.6, all outcomes 1 → Brier = (0.6-1)^2 = 0.16
        preds = [(0.6, 1)] * 10
        result = compute_calibration_metrics(preds)
        assert abs(result["brier_score"] - 0.16) < 0.001

    def test_bucket_structure(self):
        preds = [(0.3, 0), (0.3, 1), (0.7, 1), (0.7, 0)]
        result = compute_calibration_metrics(preds)
        assert len(result["buckets"]) == 2
        bucket_keys = {b["bucket"] for b in result["buckets"]}
        assert "0.3" in bucket_keys
        assert "0.7" in bucket_keys


def _create_signals_table(conn: sqlite3.Connection) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS prematch_value_signals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            snapshot_date TEXT,
            fixture_id INTEGER,
            market_id INTEGER,
            market_name TEXT,
            selection TEXT,
            bookmaker_ref_id INTEGER,
            bookmaker_exec_id INTEGER,
            odd_ref REAL,
            odd_exec REAL,
            p_ref_raw REAL,
            p_ref_novig REAL,
            fair_odds REAL,
            edge REAL,
            ev_market REAL,
            outcome INTEGER,
            kickoff_utc TEXT,
            home_team TEXT,
            away_team TEXT,
            note TEXT
        )
    """)
    conn.commit()


def _insert_signal(
    conn: sqlite3.Connection,
    *,
    snapshot_date: str,
    market_id: int,
    fair_odds: float,
    outcome: int,
    fixture_id: int = 1000,
) -> None:
    conn.execute(
        """
        INSERT INTO prematch_value_signals
            (snapshot_date, fixture_id, market_id, market_name, selection,
             bookmaker_ref_id, bookmaker_exec_id, odd_ref, odd_exec,
             p_ref_raw, p_ref_novig, fair_odds, edge, ev_market, outcome,
             kickoff_utc, home_team, away_team, note)
        VALUES (?, ?, ?, 'test', 'home', 4, 11, 2.0, 2.0,
                0.5, 0.5, ?, 0.05, 0.05, ?,
                '2026-02-15T15:30:00Z', 'Team A', 'Team B', NULL)
        """,
        (snapshot_date, fixture_id, market_id, fair_odds, outcome),
    )
    conn.commit()


class TestCheckCalibrationDrift:
    def test_no_data_returns_none(self):
        conn = sqlite3.connect(":memory:")
        _create_signals_table(conn)
        result = check_calibration_drift(conn, min_samples=5)
        assert result is None

    def test_missing_table_returns_none(self):
        conn = sqlite3.connect(":memory:")
        result = check_calibration_drift(conn)
        assert result is None

    def test_below_min_samples_returns_none(self):
        conn = sqlite3.connect(":memory:")
        _create_signals_table(conn)
        for i in range(5):
            _insert_signal(
                conn, snapshot_date=_recent_date(), market_id=1,
                fair_odds=2.0, outcome=i % 2, fixture_id=1000 + i,
            )
        result = check_calibration_drift(conn, min_samples=10)
        assert result is None

    def test_good_calibration_returns_none(self):
        conn = sqlite3.connect(":memory:")
        _create_signals_table(conn)
        # Predictions of 0.5, outcomes split 50/50 → good calibration
        for i in range(40):
            _insert_signal(
                conn, snapshot_date=_recent_date(), market_id=1,
                fair_odds=2.0, outcome=i % 2, fixture_id=1000 + i,
            )
        result = check_calibration_drift(
            conn, min_samples=30, ece_threshold=0.10, brier_threshold=0.30,
        )
        assert result is None

    def test_bad_calibration_triggers_alert(self):
        conn = sqlite3.connect(":memory:")
        _create_signals_table(conn)
        # Predictions of 0.9 (fair_odds=1.11), all outcomes 0 → terrible calibration
        for i in range(40):
            _insert_signal(
                conn, snapshot_date=_recent_date(), market_id=1,
                fair_odds=1.11, outcome=0, fixture_id=1000 + i,
            )
        result = check_calibration_drift(
            conn, min_samples=30, ece_threshold=0.10, brier_threshold=0.30,
        )
        assert result is not None
        assert result["alert_type"] == ALERT_TYPE_CALIBRATION_DRIFT
        assert "market_1" in result["details"]
        assert result["details"]["market_1"]["n_samples"] == 40

    def test_alert_contains_recommendation(self):
        conn = sqlite3.connect(":memory:")
        _create_signals_table(conn)
        for i in range(40):
            _insert_signal(
                conn, snapshot_date=_recent_date(), market_id=5,
                fair_odds=1.11, outcome=0, fixture_id=2000 + i,
            )
        result = check_calibration_drift(conn, min_samples=30)
        assert result is not None
        assert "recommendation" in result
        assert "retrain" in result["recommendation"].lower()

    def test_lookback_days_filters_old_data(self):
        conn = sqlite3.connect(":memory:")
        _create_signals_table(conn)
        # Insert old data (well beyond lookback window)
        for i in range(40):
            _insert_signal(
                conn, snapshot_date="2020-01-01", market_id=1,
                fair_odds=1.11, outcome=0, fixture_id=3000 + i,
            )
        result = check_calibration_drift(conn, lookback_days=30, min_samples=30)
        assert result is None
