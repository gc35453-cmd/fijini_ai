"""Unit tests for Fase 2 fixes.

Tests:
- P0-2: Recalibration domain — load_settled_predictions prefers model_prob
"""
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


# ---------------------------------------------------------------------------
# P0-2: load_settled_predictions prefers model_prob over 1/fair_odds
# ---------------------------------------------------------------------------
from backend.ml.b3.recalibration import load_settled_predictions  # noqa: E402


def _create_pvs_with_model_prob(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE prematch_value_signals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            snapshot_date TEXT, fixture_id INTEGER,
            league_id INTEGER, market_id INTEGER,
            fair_odds REAL, outcome INTEGER,
            model_prob REAL
        )
        """
    )
    conn.commit()


def test_load_settled_prefers_model_prob(tmp_path: Path) -> None:
    """When model_prob is populated, use it instead of 1/fair_odds."""
    db = tmp_path / "recalib.db"
    with sqlite3.connect(str(db)) as conn:
        _create_pvs_with_model_prob(conn)
        # model_prob=0.60, fair_odds=2.0 (→ 1/fair_odds = 0.50)
        conn.execute(
            """INSERT INTO prematch_value_signals
               (snapshot_date, fixture_id, league_id, market_id, fair_odds, outcome, model_prob)
               VALUES (date('now'), 1, 78, 1, 2.0, 1, 0.60)"""
        )
        conn.commit()

        pairs = load_settled_predictions(conn, league_id=78, market_id=1, lookback_days=7)

    assert len(pairs) == 1
    prob, outcome = pairs[0]
    assert abs(prob - 0.60) < 1e-6, f"Expected model_prob 0.60, got {prob}"
    assert outcome == 1


def test_load_settled_falls_back_to_fair_odds(tmp_path: Path) -> None:
    """When model_prob is NULL, fall back to 1/fair_odds."""
    db = tmp_path / "recalib_fallback.db"
    with sqlite3.connect(str(db)) as conn:
        _create_pvs_with_model_prob(conn)
        # model_prob=NULL, fair_odds=2.5 (→ 1/fair_odds = 0.40)
        conn.execute(
            """INSERT INTO prematch_value_signals
               (snapshot_date, fixture_id, league_id, market_id, fair_odds, outcome, model_prob)
               VALUES (date('now'), 1, 78, 1, 2.5, 0, NULL)"""
        )
        conn.commit()

        pairs = load_settled_predictions(conn, league_id=78, market_id=1, lookback_days=7)

    assert len(pairs) == 1
    prob, outcome = pairs[0]
    assert abs(prob - 0.40) < 1e-6, f"Expected 1/fair_odds=0.40, got {prob}"
    assert outcome == 0


def test_load_settled_legacy_db_without_model_prob(tmp_path: Path) -> None:
    """Legacy DB without model_prob column should still work via fair_odds."""
    db = tmp_path / "recalib_legacy.db"
    with sqlite3.connect(str(db)) as conn:
        conn.execute(
            """
            CREATE TABLE prematch_value_signals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                snapshot_date TEXT, fixture_id INTEGER,
                league_id INTEGER, market_id INTEGER,
                fair_odds REAL, outcome INTEGER
            )
            """
        )
        conn.execute(
            """INSERT INTO prematch_value_signals
               (snapshot_date, fixture_id, league_id, market_id, fair_odds, outcome)
               VALUES (date('now'), 1, 78, 1, 2.0, 1)"""
        )
        conn.commit()

        pairs = load_settled_predictions(conn, league_id=78, market_id=1, lookback_days=7)

    assert len(pairs) == 1
    prob, _ = pairs[0]
    assert abs(prob - 0.50) < 1e-6, "Should use 1/fair_odds when column absent"
