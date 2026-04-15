"""Tests for P0 (duplicate active exposure) and P1 (CLV source filter).

P0: pick_paper_bets must not insert a new bet if an active equivalent
    (same fixture_id, market_id, selection) already exists — regardless of
    snapshot_date.

P1: capture_closing_odds must filter odds_snapshots by source so that CLV
    is never contaminated by cross-source odds.
"""
from __future__ import annotations

import math
import sqlite3
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.services.odds_snapshots_service import ensure_odds_snapshots_schema
from scripts.papertrade_value_signals import (
    EXECUTION_STATUS_EXECUTED,
    EXECUTION_STATUS_PENDING,
    EXECUTION_STATUS_SKIPPED,
    capture_closing_odds,
    ensure_paper_bets_schema,
    pick_paper_bets,
)


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def _create_base_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS prematch_value_signals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            snapshot_date TEXT NOT NULL,
            fixture_id INTEGER NOT NULL,
            market_id INTEGER NOT NULL,
            market_name TEXT NOT NULL,
            selection TEXT NOT NULL,
            bookmaker_exec_id INTEGER NOT NULL,
            bookmaker_exec_name TEXT NOT NULL,
            odd_exec REAL NOT NULL,
            fair_odds REAL,
            edge REAL,
            ev_market REAL,
            kickoff_utc TEXT,
            status TEXT,
            p_ref_novig REAL,
            note TEXT,
            bookmaker_ref_id INTEGER,
            bookmaker_ref_name TEXT,
            model_prob REAL,
            line REAL,
            model_source TEXT,
            league_id INTEGER
        );
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS fixtures_results (
            fixture_id INTEGER PRIMARY KEY,
            status TEXT NOT NULL,
            goals_home INTEGER,
            goals_away INTEGER,
            kickoff_utc TEXT,
            league_id INTEGER
        );
        """
    )
    conn.commit()


def _insert_signal(
    conn: sqlite3.Connection,
    snapshot_date: str,
    fixture_id: int,
    market_id: int = 1,
    selection: str = "Home",
    odd_exec: float = 2.10,
    edge: float = 0.05,
    ev_market: float = 0.10,
) -> None:
    conn.execute(
        """
        INSERT INTO prematch_value_signals (
            snapshot_date, fixture_id, market_id, market_name, selection,
            bookmaker_ref_id, bookmaker_ref_name,
            bookmaker_exec_id, bookmaker_exec_name,
            odd_exec, fair_odds, edge, ev_market,
            kickoff_utc, status, p_ref_novig, note,
            model_prob, model_source
        ) VALUES (?, ?, ?, 'Match Winner', ?, 4, 'Pinnacle', 11, '1xBet',
                  ?, 2.00, ?, ?, '2026-04-10T15:00:00+00:00', 'NS', 0.50, NULL,
                  0.55, 'calibrated_b3')
        """,
        (snapshot_date, fixture_id, market_id, selection, odd_exec, edge, ev_market),
    )
    conn.commit()


# ===========================================================================
# P0: Duplicate active exposure tests
# ===========================================================================


class TestP0DuplicateActiveExposure:
    """pick_paper_bets must block cross-snapshot duplicate active bets."""

    def test_blocks_second_bet_different_snapshot(self) -> None:
        """Same (fixture_id, market_id, selection), different snapshot_date → blocked."""
        with tempfile.NamedTemporaryFile(suffix=".db") as tf:
            with sqlite3.connect(tf.name) as conn:
                _create_base_schema(conn)
                ensure_paper_bets_schema(conn)

                conn.execute(
                    "INSERT INTO fixtures_results (fixture_id, status) VALUES (?, ?)",
                    (5001, "NS"),
                )
                # Day 1 signal
                _insert_signal(conn, "2026-04-05", 5001)
                out1 = pick_paper_bets(
                    conn, "2026-04-05", min_edge=0.01, min_ev=0.01,
                    only_complete_baseline=True, limit=10,
                )
                assert out1["picked_rows_inserted"] == 1

                # Day 2: same fixture, same market, same selection
                _insert_signal(conn, "2026-04-06", 5001)
                out2 = pick_paper_bets(
                    conn, "2026-04-06", min_edge=0.01, min_ev=0.01,
                    only_complete_baseline=True, limit=10,
                )
                assert out2["picked_rows_inserted"] == 0
                assert out2["skipped_active_exposure"] == 1

                count = conn.execute("SELECT COUNT(*) FROM paper_bets WHERE fixture_id = 5001").fetchone()[0]
                assert count == 1

    def test_allows_bet_after_settlement(self) -> None:
        """A settled bet should NOT block a new one on the same outcome."""
        with tempfile.NamedTemporaryFile(suffix=".db") as tf:
            with sqlite3.connect(tf.name) as conn:
                _create_base_schema(conn)
                ensure_paper_bets_schema(conn)

                conn.execute(
                    "INSERT INTO fixtures_results (fixture_id, status) VALUES (?, ?)",
                    (5002, "NS"),
                )
                _insert_signal(conn, "2026-04-05", 5002)
                pick_paper_bets(
                    conn, "2026-04-05", min_edge=0.01, min_ev=0.01,
                    only_complete_baseline=True, limit=10,
                )

                # Manually settle the first bet
                conn.execute(
                    "UPDATE paper_bets SET result = 1, roi = 1.0, settled_at_utc = '2026-04-05T20:00:00Z' WHERE fixture_id = 5002"
                )
                conn.commit()

                # Day 2: same fixture reappears (e.g., different round)
                _insert_signal(conn, "2026-04-06", 5002)
                out = pick_paper_bets(
                    conn, "2026-04-06", min_edge=0.01, min_ev=0.01,
                    only_complete_baseline=True, limit=10,
                )
                assert out["picked_rows_inserted"] == 1

    def test_allows_bet_after_skip(self) -> None:
        """A skipped bet (no exposure) should NOT block a new one."""
        with tempfile.NamedTemporaryFile(suffix=".db") as tf:
            with sqlite3.connect(tf.name) as conn:
                _create_base_schema(conn)
                ensure_paper_bets_schema(conn)

                conn.execute(
                    "INSERT INTO fixtures_results (fixture_id, status) VALUES (?, ?)",
                    (5003, "NS"),
                )
                _insert_signal(conn, "2026-04-05", 5003)
                pick_paper_bets(
                    conn, "2026-04-05", min_edge=0.01, min_ev=0.01,
                    only_complete_baseline=True, limit=10,
                )

                # Mark first bet as skipped
                conn.execute(
                    "UPDATE paper_bets SET execution_status = ? WHERE fixture_id = 5003",
                    (EXECUTION_STATUS_SKIPPED,),
                )
                conn.commit()

                # Day 2: same outcome → should be allowed since skipped has no exposure
                _insert_signal(conn, "2026-04-06", 5003)
                out = pick_paper_bets(
                    conn, "2026-04-06", min_edge=0.01, min_ev=0.01,
                    only_complete_baseline=True, limit=10,
                )
                assert out["picked_rows_inserted"] == 1

    def test_blocks_pending_execution(self, monkeypatch) -> None:
        """A pending_execution bet should block duplicates."""
        # Disable auto-confirm so the bet stays pending_execution
        monkeypatch.setattr("backend.papertrade_scope.AUTO_CONFIRM_PICKS", False)
        with tempfile.NamedTemporaryFile(suffix=".db") as tf:
            with sqlite3.connect(tf.name) as conn:
                _create_base_schema(conn)
                ensure_paper_bets_schema(conn)

                conn.execute(
                    "INSERT INTO fixtures_results (fixture_id, status) VALUES (?, ?)",
                    (5004, "NS"),
                )
                _insert_signal(conn, "2026-04-05", 5004)
                pick_paper_bets(
                    conn, "2026-04-05", min_edge=0.01, min_ev=0.01,
                    only_complete_baseline=True, limit=10,
                )

                # Verify it's pending_execution
                es = conn.execute(
                    "SELECT execution_status FROM paper_bets WHERE fixture_id = 5004"
                ).fetchone()[0]
                assert es == EXECUTION_STATUS_PENDING

                # Day 2: blocked
                _insert_signal(conn, "2026-04-06", 5004)
                out = pick_paper_bets(
                    conn, "2026-04-06", min_edge=0.01, min_ev=0.01,
                    only_complete_baseline=True, limit=10,
                )
                assert out["picked_rows_inserted"] == 0
                assert out["skipped_active_exposure"] == 1

    def test_blocks_executed(self) -> None:
        """An executed bet should block duplicates."""
        with tempfile.NamedTemporaryFile(suffix=".db") as tf:
            with sqlite3.connect(tf.name) as conn:
                _create_base_schema(conn)
                ensure_paper_bets_schema(conn)

                conn.execute(
                    "INSERT INTO fixtures_results (fixture_id, status) VALUES (?, ?)",
                    (5005, "NS"),
                )
                _insert_signal(conn, "2026-04-05", 5005)
                pick_paper_bets(
                    conn, "2026-04-05", min_edge=0.01, min_ev=0.01,
                    only_complete_baseline=True, limit=10,
                )

                conn.execute(
                    "UPDATE paper_bets SET execution_status = ?, executed_odds = 2.10 WHERE fixture_id = 5005",
                    (EXECUTION_STATUS_EXECUTED,),
                )
                conn.commit()

                _insert_signal(conn, "2026-04-06", 5005)
                out = pick_paper_bets(
                    conn, "2026-04-06", min_edge=0.01, min_ev=0.01,
                    only_complete_baseline=True, limit=10,
                )
                assert out["picked_rows_inserted"] == 0
                assert out["skipped_active_exposure"] == 1

    def test_blocks_legacy_null_execution_status(self) -> None:
        """Legacy bets (execution_status=NULL) should block duplicates."""
        with tempfile.NamedTemporaryFile(suffix=".db") as tf:
            with sqlite3.connect(tf.name) as conn:
                _create_base_schema(conn)
                ensure_paper_bets_schema(conn)

                conn.execute(
                    "INSERT INTO fixtures_results (fixture_id, status) VALUES (?, ?)",
                    (5006, "NS"),
                )
                # Insert legacy bet directly (NULL execution_status)
                conn.execute(
                    """
                    INSERT INTO paper_bets (
                        snapshot_date, fixture_id, market_id, market_name, selection,
                        bookmaker_exec_id, bookmaker_exec_name, odd_exec,
                        picked_at_utc, execution_status
                    ) VALUES ('2026-04-04', 5006, 1, 'Match Winner', 'Home',
                              11, '1xBet', 2.10, '2026-04-04T10:00:00Z', NULL)
                    """
                )
                conn.commit()

                _insert_signal(conn, "2026-04-06", 5006)
                out = pick_paper_bets(
                    conn, "2026-04-06", min_edge=0.01, min_ev=0.01,
                    only_complete_baseline=True, limit=10,
                )
                assert out["picked_rows_inserted"] == 0
                assert out["skipped_active_exposure"] == 1

    def test_different_selection_not_blocked(self) -> None:
        """Different selections on the same fixture+market are independent."""
        with tempfile.NamedTemporaryFile(suffix=".db") as tf:
            with sqlite3.connect(tf.name) as conn:
                _create_base_schema(conn)
                ensure_paper_bets_schema(conn)

                conn.execute(
                    "INSERT INTO fixtures_results (fixture_id, status) VALUES (?, ?)",
                    (5007, "NS"),
                )
                _insert_signal(conn, "2026-04-05", 5007, selection="Home")
                pick_paper_bets(
                    conn, "2026-04-05", min_edge=0.01, min_ev=0.01,
                    only_complete_baseline=True, limit=10,
                )

                # Different selection on same fixture → allowed
                _insert_signal(conn, "2026-04-06", 5007, selection="Draw")
                out = pick_paper_bets(
                    conn, "2026-04-06", min_edge=0.01, min_ev=0.01,
                    only_complete_baseline=True, limit=10,
                )
                assert out["picked_rows_inserted"] == 1
                assert out.get("skipped_active_exposure", 0) == 0


# ===========================================================================
# P1: CLV source filter tests
# ===========================================================================


class TestP1CLVSourceFilter:
    """capture_closing_odds must only use odds from the same source as the bet."""

    def _setup_tables(self, conn: sqlite3.Connection) -> None:
        ensure_paper_bets_schema(conn)
        ensure_odds_snapshots_schema(conn)
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS fixtures_results (
                fixture_id INTEGER PRIMARY KEY,
                status TEXT NOT NULL,
                goals_home INTEGER,
                goals_away INTEGER,
                kickoff_utc TEXT
            )
            """
        )
        conn.commit()

    def _insert_bet(
        self,
        conn: sqlite3.Connection,
        bet_id: int = 1,
        fixture_id: int = 100,
        bookmaker_exec_id: int = 11,
        odd_exec: float = 2.00,
        odds_source: str = "api_football",
    ) -> None:
        conn.execute(
            """
            INSERT OR REPLACE INTO paper_bets
                (id, snapshot_date, fixture_id, market_id, market_name, selection,
                 bookmaker_exec_id, bookmaker_exec_name, odd_exec, edge, ev_market,
                 picked_at_utc, stake, odds_source)
            VALUES (?, '2026-04-07', ?, 1, 'Match Winner', 'Home',
                    ?, '1xBet', ?, 0.05, 0.10,
                    '2026-04-07T10:00:00Z', 1.0, ?)
            """,
            (bet_id, fixture_id, bookmaker_exec_id, odd_exec, odds_source),
        )
        conn.commit()

    def _insert_snapshot(
        self,
        conn: sqlite3.Connection,
        fixture_id: int = 100,
        bookmaker_id: int = 11,
        odds: float = 1.90,
        source: str = "api_football",
        captured_at_utc: str = "2026-04-07T14:00:00Z",
    ) -> None:
        conn.execute(
            """
            INSERT INTO odds_snapshots
                (fixture_id, market_id, market_key, line, selection_key,
                 provider_selection, bookmaker_id, bookmaker_name, odds, odds_hash,
                 captured_at_utc, is_closing, source, raw_json)
            VALUES (?, 1, 'match_winner', NULL, 'home', 'home',
                    ?, '1xBet', ?, ?, ?, 0, ?, '{}')
            """,
            (fixture_id, bookmaker_id, odds, f"hash_{source}_{odds}", captured_at_utc, source),
        )
        conn.commit()

    def test_uses_matching_source(self, tmp_path: Path) -> None:
        """CLV should use odds_snapshot from the same source as the bet."""
        db = tmp_path / "clv_source.db"
        with sqlite3.connect(str(db)) as conn:
            self._setup_tables(conn)
            self._insert_bet(conn, odds_source="api_football", odd_exec=2.00)

            # Two snapshots: api_football (1.85) and free_tier (1.50)
            self._insert_snapshot(conn, odds=1.85, source="api_football")
            self._insert_snapshot(conn, odds=1.50, source="free_tier")

            updated = capture_closing_odds(conn)

            assert updated == 1
            row = conn.execute(
                "SELECT closing_odds, clv FROM paper_bets WHERE id = 1"
            ).fetchone()
            # Must use api_football (1.85), NOT free_tier (1.50)
            assert row[0] == pytest.approx(1.85)
            assert row[1] == pytest.approx(math.log(1.85 / 2.00), abs=1e-6)

    def test_ignores_different_source(self, tmp_path: Path) -> None:
        """If only a different source has snapshots, CLV is not computed."""
        db = tmp_path / "clv_nosource.db"
        with sqlite3.connect(str(db)) as conn:
            self._setup_tables(conn)
            self._insert_bet(conn, odds_source="api_football", odd_exec=2.00)

            # Only free_tier snapshot available
            self._insert_snapshot(conn, odds=1.50, source="free_tier")

            updated = capture_closing_odds(conn)

            assert updated == 0
            row = conn.execute(
                "SELECT closing_odds FROM paper_bets WHERE id = 1"
            ).fetchone()
            assert row[0] is None

    def test_legacy_bet_null_source_uses_fallback(self, tmp_path: Path, monkeypatch) -> None:
        """Legacy bets (odds_source=NULL) fall back to DATA_SOURCE_MODE."""
        monkeypatch.setattr(
            "scripts.papertrade_value_signals.DATA_SOURCE_MODE", "api_football"
        )
        db = tmp_path / "clv_legacy.db"
        with sqlite3.connect(str(db)) as conn:
            self._setup_tables(conn)
            # Insert bet WITHOUT odds_source (legacy)
            conn.execute(
                """
                INSERT INTO paper_bets
                    (id, snapshot_date, fixture_id, market_id, market_name, selection,
                     bookmaker_exec_id, bookmaker_exec_name, odd_exec, edge, ev_market,
                     picked_at_utc, stake, odds_source)
                VALUES (1, '2026-04-07', 100, 1, 'Match Winner', 'Home',
                        11, '1xBet', 2.00, 0.05, 0.10,
                        '2026-04-07T10:00:00Z', 1.0, NULL)
                """
            )
            conn.commit()

            # api_football snapshot
            self._insert_snapshot(conn, odds=1.90, source="api_football")
            # free_tier snapshot (should be ignored thanks to fallback)
            self._insert_snapshot(conn, odds=1.50, source="free_tier")

            updated = capture_closing_odds(conn)

            assert updated == 1
            row = conn.execute(
                "SELECT closing_odds FROM paper_bets WHERE id = 1"
            ).fetchone()
            assert row[0] == pytest.approx(1.90)

    def test_odds_source_stored_at_pick_time(self, monkeypatch) -> None:
        """pick_paper_bets must store odds_source in the inserted row."""
        monkeypatch.setattr(
            "scripts.papertrade_value_signals.DATA_SOURCE_MODE", "api_football"
        )
        with tempfile.NamedTemporaryFile(suffix=".db") as tf:
            with sqlite3.connect(tf.name) as conn:
                _create_base_schema(conn)
                ensure_paper_bets_schema(conn)

                conn.execute(
                    "INSERT INTO fixtures_results (fixture_id, status) VALUES (?, ?)",
                    (6001, "NS"),
                )
                _insert_signal(conn, "2026-04-07", 6001)
                pick_paper_bets(
                    conn, "2026-04-07", min_edge=0.01, min_ev=0.01,
                    only_complete_baseline=True, limit=10,
                )

                conn.row_factory = sqlite3.Row
                bet = conn.execute(
                    "SELECT odds_source FROM paper_bets WHERE fixture_id = 6001"
                ).fetchone()
                assert bet is not None
                assert bet["odds_source"] == "api_football"
