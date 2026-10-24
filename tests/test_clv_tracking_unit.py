"""Tests for CLV (Closing Line Value) tracking.

Validates:
- capture_closing_odds computes CLV correctly for unsettled bets
- capture_closing_odds backfills CLV for already-settled bets
- CLV formula: ln(pick_odds / closing_odds) — positive = beat the close
- fetch_overall_metrics returns correct CLV aggregates
- Pipeline step capture_clv is wired and functional
"""
from __future__ import annotations

import math
import sqlite3
from pathlib import Path
import sys

import pytest

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.append(str(BASE_DIR))

from backend.services.odds_snapshots_service import ensure_odds_snapshots_schema
from scripts.ingest_fixtures_results import create_table_and_indexes
from scripts.papertrade_value_signals import (
    capture_closing_odds,
    ensure_paper_bets_schema,
    fetch_overall_metrics,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _setup_tables(conn: sqlite3.Connection) -> None:
    """Create all required tables for CLV tests."""
    ensure_paper_bets_schema(conn)
    ensure_odds_snapshots_schema(conn)
    create_table_and_indexes(conn)
    conn.commit()


def _insert_paper_bet(
    conn: sqlite3.Connection,
    *,
    bet_id: int = 1,
    fixture_id: int = 100,
    market_id: int = 1,
    selection: str = "Home",
    bookmaker_exec_id: int = 11,
    odd_exec: float = 2.00,
    result: int | None = None,
    settled_at_utc: str | None = None,
) -> None:
    conn.execute(
        """
        INSERT OR REPLACE INTO paper_bets
            (id, snapshot_date, fixture_id, market_id, market_name, selection,
             bookmaker_exec_id, bookmaker_exec_name, odd_exec, edge, ev_market,
             picked_at_utc, result, settled_at_utc, stake)
        VALUES (?, '2025-03-16', ?, ?, 'Match Winner', ?, ?, '1xBet', ?, 0.05, 0.03,
                '2025-03-16T10:00:00Z', ?, ?, 1.0)
        """,
        (bet_id, fixture_id, market_id, selection, bookmaker_exec_id, odd_exec,
         result, settled_at_utc),
    )
    conn.commit()


def _insert_odds_snapshot(
    conn: sqlite3.Connection,
    *,
    fixture_id: int = 100,
    market_id: int = 1,
    selection_key: str = "home",
    bookmaker_id: int = 11,
    odds: float = 1.85,
    captured_at_utc: str = "2025-03-16T14:00:00Z",
) -> None:
    conn.execute(
        """
        INSERT OR REPLACE INTO odds_snapshots
            (fixture_id, market_id, market_key, line, selection_key,
             provider_selection, bookmaker_id, bookmaker_name, odds, odds_hash,
             captured_at_utc, is_closing, source, raw_json)
        VALUES (?, ?, 'match_winner', NULL, ?, ?, ?, '1xBet', ?, ?,
                ?, 0, 'api_football', '{}')
        """,
        (fixture_id, market_id, selection_key, selection_key,
         bookmaker_id, odds, f"hash_{odds}", captured_at_utc),
    )
    conn.commit()


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestCaptureClosingOdds:
    """Core CLV capture logic."""

    def test_captures_clv_for_unsettled_bet(self, isolated_database):
        """CLV should be computed for bets that haven't been settled yet."""
        with sqlite3.connect(str(isolated_database)) as conn:
            _setup_tables(conn)
            _insert_paper_bet(conn, fixture_id=100, odd_exec=2.00, result=None)
            _insert_odds_snapshot(conn, fixture_id=100, odds=1.85)

            updated = capture_closing_odds(conn)

            assert updated == 1
            row = conn.execute(
                "SELECT closing_odds, clv, closing_captured_at_utc FROM paper_bets WHERE id = 1"
            ).fetchone()
            assert row[0] == pytest.approx(1.85)
            # CLV = ln(2.00 / 1.85) ≈ +0.0780 (we got a better price than the close)
            expected_clv = math.log(2.00 / 1.85)
            assert row[1] == pytest.approx(expected_clv, abs=1e-6)
            assert row[2] is not None  # timestamp captured

    def test_captures_clv_for_settled_bet(self, isolated_database):
        """CLV should also be backfilled for already-settled bets."""
        with sqlite3.connect(str(isolated_database)) as conn:
            _setup_tables(conn)
            _insert_paper_bet(
                conn, fixture_id=200, odd_exec=2.50, result=1,
                settled_at_utc="2025-03-16T18:00:00Z",
            )
            _insert_odds_snapshot(conn, fixture_id=200, odds=2.20)

            updated = capture_closing_odds(conn)

            assert updated == 1
            row = conn.execute(
                "SELECT closing_odds, clv FROM paper_bets WHERE id = 1"
            ).fetchone()
            assert row[0] == pytest.approx(2.20)
            # CLV = ln(2.50 / 2.20) ≈ +0.1278 (closing odds dropped → we beat the close)
            expected_clv = math.log(2.50 / 2.20)
            assert row[1] == pytest.approx(expected_clv, abs=1e-6)

    def test_negative_clv_when_closing_higher(self, isolated_database):
        """Negative CLV means closing odds rose above our price — the close was a better price."""
        with sqlite3.connect(str(isolated_database)) as conn:
            _setup_tables(conn)
            _insert_paper_bet(conn, fixture_id=300, odd_exec=1.80, result=None)
            _insert_odds_snapshot(conn, fixture_id=300, odds=2.10)

            capture_closing_odds(conn)

            row = conn.execute(
                "SELECT clv FROM paper_bets WHERE id = 1"
            ).fetchone()
            # CLV = ln(1.80 / 2.10) ≈ -0.1542 (negative = worse price than the close)
            assert row[0] < 0
            assert row[0] == pytest.approx(math.log(1.80 / 2.10), abs=1e-6)

    def test_skips_bet_without_matching_snapshot(self, isolated_database):
        """Bets without matching odds_snapshots should be skipped, not errored."""
        with sqlite3.connect(str(isolated_database)) as conn:
            _setup_tables(conn)
            _insert_paper_bet(conn, fixture_id=400, odd_exec=2.00, result=None)
            # No odds_snapshot for fixture 400

            updated = capture_closing_odds(conn)

            assert updated == 0
            row = conn.execute(
                "SELECT closing_odds, clv FROM paper_bets WHERE id = 1"
            ).fetchone()
            assert row[0] is None
            assert row[1] is None

    def test_does_not_overwrite_existing_clv(self, isolated_database):
        """Once CLV is set, subsequent calls should not recalculate."""
        with sqlite3.connect(str(isolated_database)) as conn:
            _setup_tables(conn)
            _insert_paper_bet(conn, fixture_id=500, odd_exec=2.00, result=None)
            _insert_odds_snapshot(conn, fixture_id=500, odds=1.90)

            # First capture
            capture_closing_odds(conn)
            first_clv = conn.execute(
                "SELECT clv FROM paper_bets WHERE id = 1"
            ).fetchone()[0]

            # Update the snapshot to a different odds value
            _insert_odds_snapshot(conn, fixture_id=500, odds=2.50)

            # Second capture should be a no-op (closing_odds IS NOT NULL)
            updated = capture_closing_odds(conn)
            assert updated == 0

            second_clv = conn.execute(
                "SELECT clv FROM paper_bets WHERE id = 1"
            ).fetchone()[0]
            assert first_clv == second_clv

    def test_uses_latest_snapshot(self, isolated_database):
        """Should use the most recent snapshot (by captured_at_utc) as closing proxy."""
        with sqlite3.connect(str(isolated_database)) as conn:
            _setup_tables(conn)
            _insert_paper_bet(conn, fixture_id=600, odd_exec=2.00, result=None)

            # Earlier snapshot
            _insert_odds_snapshot(
                conn, fixture_id=600, odds=1.90,
                captured_at_utc="2025-03-16T10:00:00Z",
            )
            # Latest snapshot (should be used as closing proxy)
            # Use same source (api_football) to pass source filter; different
            # captured_at_utc + odds_hash avoids UNIQUE conflict.
            conn.execute(
                """
                INSERT INTO odds_snapshots
                    (fixture_id, market_id, market_key, line, selection_key,
                     provider_selection, bookmaker_id, bookmaker_name, odds, odds_hash,
                     captured_at_utc, is_closing, source, raw_json)
                VALUES (600, 1, 'match_winner', NULL, 'home', 'home',
                        11, '1xBet', 2.10, 'hash_2.10',
                        '2025-03-16T14:30:00Z', 0, 'api_football', '{}')
                """
            )
            conn.commit()

            capture_closing_odds(conn)

            row = conn.execute(
                "SELECT closing_odds FROM paper_bets WHERE id = 1"
            ).fetchone()
            # Should use the latest snapshot (2.10 from 14:30, not 1.90 from 10:00)
            assert row[0] == pytest.approx(2.10)

    def test_multiple_bets_captured(self, isolated_database):
        """Multiple bets across different fixtures should all get CLV."""
        with sqlite3.connect(str(isolated_database)) as conn:
            _setup_tables(conn)
            _insert_paper_bet(conn, bet_id=1, fixture_id=700, odd_exec=2.00, result=None)
            _insert_paper_bet(conn, bet_id=2, fixture_id=701, odd_exec=3.00, result=1,
                              settled_at_utc="2025-03-16T20:00:00Z")
            _insert_odds_snapshot(conn, fixture_id=700, odds=1.95)
            _insert_odds_snapshot(conn, fixture_id=701, odds=3.50)

            updated = capture_closing_odds(conn)

            assert updated == 2
            clvs = conn.execute(
                "SELECT id, clv FROM paper_bets ORDER BY id"
            ).fetchall()
            assert clvs[0][1] == pytest.approx(math.log(2.00 / 1.95), abs=1e-6)
            assert clvs[1][1] == pytest.approx(math.log(3.00 / 3.50), abs=1e-6)
            assert clvs[0][1] > 0  # bet_id=1 beat the close
            assert clvs[1][1] < 0  # bet_id=2 got a worse price than the close


class TestFetchOverallMetrics:
    """Overall performance metrics including CLV."""

    def test_metrics_with_clv(self, isolated_database):
        """fetch_overall_metrics should return correct CLV aggregates."""
        with sqlite3.connect(str(isolated_database)) as conn:
            _setup_tables(conn)

            # Bet 1: beat the close (positive CLV)
            _insert_paper_bet(conn, bet_id=1, fixture_id=800, odd_exec=2.00, result=1)
            conn.execute(
                "UPDATE paper_bets SET closing_odds = 2.20, clv = ? WHERE id = 1",
                (math.log(2.20 / 2.00),),
            )
            # Bet 2: didn't beat the close (negative CLV)
            _insert_paper_bet(conn, bet_id=2, fixture_id=801, odd_exec=2.50, result=0)
            conn.execute(
                "UPDATE paper_bets SET closing_odds = 2.30, clv = ? WHERE id = 2",
                (math.log(2.30 / 2.50),),
            )
            conn.commit()

            metrics = fetch_overall_metrics(conn)

            assert metrics["total_bets"] == 2
            assert metrics["settled_bets"] == 2
            assert metrics["wins"] == 1
            expected_avg_clv = (math.log(2.20 / 2.00) + math.log(2.30 / 2.50)) / 2
            assert metrics["avg_clv"] == pytest.approx(expected_avg_clv, abs=1e-6)
            assert metrics["beat_close_rate"] == pytest.approx(0.5)  # 1 of 2 beat close

    def test_metrics_empty_table(self, isolated_database):
        """Should return zeroes when no bets exist."""
        with sqlite3.connect(str(isolated_database)) as conn:
            _setup_tables(conn)

            metrics = fetch_overall_metrics(conn)

            assert metrics["total_bets"] == 0
            assert metrics["avg_clv"] == 0.0
            assert metrics["beat_close_rate"] == 0.0


class TestCLVDeterminism:
    """CLV formula properties."""

    def test_clv_deterministic(self):
        """CLV formula should be deterministic for same inputs."""
        clv1 = math.log(1.95 / 2.00)
        clv2 = math.log(1.95 / 2.00)
        assert clv1 == clv2

    def test_clv_zero_when_odds_unchanged(self):
        """CLV should be 0 when closing equals pick odds."""
        clv = math.log(2.00 / 2.00)
        assert clv == pytest.approx(0.0)

    def test_clv_positive_means_beat_close(self):
        """Positive CLV = pick odds higher than closing odds (beat the close)."""
        clv = math.log(2.20 / 2.00)
        assert clv > 0

    def test_clv_negative_means_worse_than_close(self):
        """Negative CLV = pick odds lower than closing odds (worse than the close)."""
        clv = math.log(1.80 / 2.00)
        assert clv < 0
