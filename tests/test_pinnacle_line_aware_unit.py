"""Regression test for cross-line Pinnacle reference bug.

Bug: load_pinnacle_devigged_probs() used to only load Pinnacle odds for M5
line=2.5, then the compute_signals lookup matched "over"/"under" selection_key
regardless of line. This meant Over 3.5 picks used Over 2.5 Pinnacle reference,
inflating edge by 40-80%.

Fix: load_pinnacle_devigged_probs() now returns a dict keyed by (market_id,
line_key) and the lookup uses _line_key(market_id, item_line) to match the
correct line.
"""
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.compute_prematch_value_signals import (
    _LINE_AWARE_MARKET_IDS,
    _line_key,
    load_pinnacle_devigged_probs,
)


def _create_odds_snapshots_table(conn: sqlite3.Connection) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS odds_snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            fixture_id INTEGER NOT NULL,
            market_id INTEGER NOT NULL,
            line REAL,
            selection_key TEXT NOT NULL,
            provider_selection TEXT NOT NULL DEFAULT '',
            bookmaker_id INTEGER NOT NULL,
            odds REAL NOT NULL,
            odds_hash TEXT NOT NULL DEFAULT '',
            captured_at_utc TEXT NOT NULL,
            source TEXT NOT NULL DEFAULT 'api_football',
            is_closing INTEGER NOT NULL DEFAULT 0,
            UNIQUE(fixture_id, market_id, line, selection_key, provider_selection, bookmaker_id, source)
        )
    """)


def _insert_pinnacle_odds(
    conn: sqlite3.Connection,
    fixture_id: int,
    market_id: int,
    line: float,
    over_odds: float,
    under_odds: float,
) -> None:
    captured = "2026-04-03T05:42:00Z"
    for sel, odds in [("over", over_odds), ("under", under_odds)]:
        conn.execute(
            """INSERT OR REPLACE INTO odds_snapshots
               (fixture_id, market_id, line, selection_key, bookmaker_id, odds,
                captured_at_utc, source)
               VALUES (?, ?, ?, ?, 4, ?, ?, 'api_football')""",
            (fixture_id, market_id, line, sel, odds, captured),
        )


def _insert_pinnacle_m1(
    conn: sqlite3.Connection,
    fixture_id: int,
    home_odds: float,
    draw_odds: float,
    away_odds: float,
) -> None:
    captured = "2026-04-03T05:42:00Z"
    for sel, odds in [("home", home_odds), ("draw", draw_odds), ("away", away_odds)]:
        conn.execute(
            """INSERT OR REPLACE INTO odds_snapshots
               (fixture_id, market_id, line, selection_key, bookmaker_id, odds,
                captured_at_utc, source)
               VALUES (?, 1, NULL, ?, 4, ?, ?, 'api_football')""",
            (fixture_id, sel, odds, captured),
        )


class TestLineKey:
    def test_m5_with_line(self):
        assert _line_key(5, 3.5) == 3.5
        assert _line_key(5, 2.5) == 2.5
        assert _line_key(5, 1.5) == 1.5

    def test_m1_no_line(self):
        assert _line_key(1, None) is None
        assert _line_key(1, 2.5) is None  # M1 is never line-aware

    def test_m8_no_line(self):
        assert _line_key(8, None) is None

    def test_m45_with_line(self):
        assert _line_key(45, 9.5) == 9.5

    def test_m80_with_line(self):
        assert _line_key(80, 4.5) == 4.5

    def test_m31_with_line(self):
        assert _line_key(31, -0.5) == -0.5

    def test_line_aware_market_ids(self):
        assert 5 in _LINE_AWARE_MARKET_IDS
        assert 31 in _LINE_AWARE_MARKET_IDS
        assert 45 in _LINE_AWARE_MARKET_IDS
        assert 80 in _LINE_AWARE_MARKET_IDS
        assert 1 not in _LINE_AWARE_MARKET_IDS
        assert 8 not in _LINE_AWARE_MARKET_IDS


class TestLoadPinnacleDevigged:
    """Test that load_pinnacle_devigged_probs returns line-specific data."""

    def test_m5_returns_separate_entries_per_line(self):
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        _create_odds_snapshots_table(conn)

        # Pinnacle odds for M5 line 2.5 and 3.5
        _insert_pinnacle_odds(conn, 100, 5, 2.5, over_odds=1.50, under_odds=2.64)
        _insert_pinnacle_odds(conn, 100, 5, 3.5, over_odds=2.26, under_odds=1.68)
        conn.commit()

        result = load_pinnacle_devigged_probs(conn, 100)

        # Should have TWO entries for M5: one for line 2.5 and one for 3.5
        assert (5, 2.5) in result
        assert (5, 3.5) in result

        # The devigged probs should be DIFFERENT
        over_25 = result[(5, 2.5)]["over"]["prob"]
        over_35 = result[(5, 3.5)]["over"]["prob"]
        assert over_25 > over_35, (
            f"Over 2.5 prob ({over_25:.4f}) should be > Over 3.5 prob ({over_35:.4f})"
        )

    def test_m5_line_35_not_confused_with_25(self):
        """Core regression: Over 3.5 must NOT get Over 2.5 reference."""
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        _create_odds_snapshots_table(conn)

        # PSG vs Toulouse scenario
        _insert_pinnacle_odds(conn, 100, 5, 2.5, over_odds=1.50, under_odds=2.64)
        _insert_pinnacle_odds(conn, 100, 5, 3.5, over_odds=2.26, under_odds=1.68)
        conn.commit()

        result = load_pinnacle_devigged_probs(conn, 100)

        # Over 3.5 Pinnacle implied = 1/2.26 ≈ 0.4425
        # Over 2.5 Pinnacle implied = 1/1.50 ≈ 0.6667
        # Devigged Over 3.5 should be around 0.42, NOT 0.65
        over_35_prob = result[(5, 3.5)]["over"]["prob"]
        assert over_35_prob < 0.50, (
            f"Over 3.5 devig prob should be <50% but got {over_35_prob:.4f}"
        )

        over_25_prob = result[(5, 2.5)]["over"]["prob"]
        assert over_25_prob > 0.60, (
            f"Over 2.5 devig prob should be >60% but got {over_25_prob:.4f}"
        )

    def test_m1_uses_none_line_key(self):
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        _create_odds_snapshots_table(conn)

        _insert_pinnacle_m1(conn, 100, home_odds=2.10, draw_odds=3.40, away_odds=3.60)
        conn.commit()

        result = load_pinnacle_devigged_probs(conn, 100)

        # M1 should be keyed with line=None
        assert (1, None) in result
        assert "home" in result[(1, None)]
        assert "draw" in result[(1, None)]
        assert "away" in result[(1, None)]

    def test_m5_with_only_25_still_works(self):
        """When only line 2.5 exists, it should still be found."""
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        _create_odds_snapshots_table(conn)

        _insert_pinnacle_odds(conn, 100, 5, 2.5, over_odds=1.50, under_odds=2.64)
        conn.commit()

        result = load_pinnacle_devigged_probs(conn, 100)

        assert (5, 2.5) in result
        assert (5, 3.5) not in result  # no data for 3.5

    def test_empty_fixture_returns_empty(self):
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        _create_odds_snapshots_table(conn)
        conn.commit()

        result = load_pinnacle_devigged_probs(conn, 999)
        assert result == {}

    def test_incomplete_line_skipped(self):
        """If only 'over' exists for line 3.5 (no 'under'), skip it."""
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        _create_odds_snapshots_table(conn)

        _insert_pinnacle_odds(conn, 100, 5, 2.5, over_odds=1.50, under_odds=2.64)
        # Only insert 'over' for line 3.5 — incomplete
        conn.execute(
            """INSERT INTO odds_snapshots
               (fixture_id, market_id, line, selection_key, bookmaker_id, odds,
                captured_at_utc, source)
               VALUES (100, 5, 3.5, 'over', 4, 2.26, '2026-04-03T05:42:00Z', 'api_football')"""
        )
        conn.commit()

        result = load_pinnacle_devigged_probs(conn, 100)

        assert (5, 2.5) in result  # complete
        assert (5, 3.5) not in result  # incomplete — correctly skipped
