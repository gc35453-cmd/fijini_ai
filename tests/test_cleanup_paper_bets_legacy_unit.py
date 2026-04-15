"""Tests for scripts/cleanup_paper_bets_legacy.py (C1 + C2)."""
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.cleanup_paper_bets_legacy import (
    backfill_odds_source,
    cleanup_duplicate_active_exposure,
    main,
)
from scripts.papertrade_value_signals import ensure_paper_bets_schema
from backend.services.odds_snapshots_service import ensure_odds_snapshots_schema


def _make_db(tmp_path: Path) -> Path:
    db_path = tmp_path / "test.db"
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE prematch_value_signals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                snapshot_date TEXT, fixture_id INTEGER, market_id INTEGER,
                market_name TEXT, selection TEXT, bookmaker_exec_id INTEGER,
                bookmaker_exec_name TEXT, odd_exec REAL, fair_odds REAL,
                edge REAL, ev_market REAL, kickoff_utc TEXT, status TEXT,
                p_ref_novig REAL, note TEXT
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE fixtures_results (
                fixture_id INTEGER PRIMARY KEY, home_team TEXT, away_team TEXT,
                home_team_logo TEXT, away_team_logo TEXT, league_id INTEGER,
                season INTEGER, status TEXT NOT NULL, goals_home INTEGER,
                goals_away INTEGER, kickoff_utc TEXT
            )
            """
        )
        ensure_paper_bets_schema(conn)
        ensure_odds_snapshots_schema(conn)
        conn.commit()
    return db_path


_SNAPSHOT_SEQ = 0


@pytest.fixture(autouse=True)
def _reset_snapshot_seq():
    global _SNAPSHOT_SEQ
    _SNAPSHOT_SEQ = 0
    yield
    _SNAPSHOT_SEQ = 0


def _insert_bet(conn, *, bet_id, fixture_id, market_id=5, selection="Over 2.5",
                execution_status="executed", result=None, odds_source=None,
                snapshot_date=None):
    global _SNAPSHOT_SEQ
    if snapshot_date is None:
        # Each bet gets a unique snapshot_date to bypass the UNIQUE constraint,
        # simulating the real cross-snapshot duplicate scenario.
        _SNAPSHOT_SEQ += 1
        snapshot_date = f"2026-02-{_SNAPSHOT_SEQ:02d}"
    conn.execute(
        """
        INSERT OR REPLACE INTO paper_bets
            (id, snapshot_date, fixture_id, market_id, market_name, selection,
             bookmaker_exec_id, bookmaker_exec_name, odd_exec, edge, ev_market,
             picked_at_utc, execution_status, result, odds_source, stake)
        VALUES (?, ?, ?, ?, 'Goals Over/Under', ?, 11, '1xBet', 2.0,
                0.05, 0.03, '2026-02-07T10:00:00Z', ?, ?, ?, 1.0)
        """,
        (bet_id, snapshot_date, fixture_id, market_id, selection,
         execution_status, result, odds_source),
    )


def _insert_odds_snapshot(conn, *, fixture_id, market_id=5, bookmaker_id=11,
                          source="api_football"):
    conn.execute(
        """
        INSERT INTO odds_snapshots
            (fixture_id, market_id, market_key, line, selection_key,
             provider_selection, bookmaker_id, bookmaker_name, odds, odds_hash,
             captured_at_utc, is_closing, source, raw_json)
        VALUES (?, ?, 'over_under', NULL, 'over', 'over', ?, '1xBet', 2.0,
                'h1', '2026-02-07T14:00:00Z', 0, ?, '{}')
        """,
        (fixture_id, market_id, bookmaker_id, source),
    )


# ---------------------------------------------------------------------------
# C1: cleanup_duplicate_active_exposure
# ---------------------------------------------------------------------------

class TestC1CleanupDuplicates:

    def test_neutralizes_later_duplicates(self, tmp_path):
        db_path = _make_db(tmp_path)
        with sqlite3.connect(db_path) as conn:
            # 3 active bets on same outcome — keep id=1, skip 2 and 3
            _insert_bet(conn, bet_id=1, fixture_id=100, execution_status="executed")
            _insert_bet(conn, bet_id=2, fixture_id=100, execution_status="executed")
            _insert_bet(conn, bet_id=3, fixture_id=100, execution_status=None)  # legacy
            conn.commit()

            changed = cleanup_duplicate_active_exposure(conn)

            assert changed == 2
            rows = conn.execute(
                "SELECT id, execution_status FROM paper_bets ORDER BY id"
            ).fetchall()
            assert rows[0] == (1, "executed")  # canonical kept
            assert rows[1] == (2, "skipped")
            assert rows[2] == (3, "skipped")

    def test_does_not_touch_settled_bets(self, tmp_path):
        db_path = _make_db(tmp_path)
        with sqlite3.connect(db_path) as conn:
            _insert_bet(conn, bet_id=1, fixture_id=100, result=1)  # settled win
            _insert_bet(conn, bet_id=2, fixture_id=100, result=0)  # settled loss
            _insert_bet(conn, bet_id=3, fixture_id=100, execution_status="executed")  # active
            conn.commit()

            changed = cleanup_duplicate_active_exposure(conn)

            assert changed == 0  # only 1 active bet → no group with >1
            row = conn.execute(
                "SELECT execution_status FROM paper_bets WHERE id = 3"
            ).fetchone()
            assert row[0] == "executed"

    def test_skips_already_skipped_bets(self, tmp_path):
        db_path = _make_db(tmp_path)
        with sqlite3.connect(db_path) as conn:
            _insert_bet(conn, bet_id=1, fixture_id=100, execution_status="executed")
            _insert_bet(conn, bet_id=2, fixture_id=100, execution_status="skipped")
            conn.commit()

            changed = cleanup_duplicate_active_exposure(conn)

            assert changed == 0  # only 1 non-skipped active

    def test_idempotent(self, tmp_path):
        db_path = _make_db(tmp_path)
        with sqlite3.connect(db_path) as conn:
            _insert_bet(conn, bet_id=1, fixture_id=100)
            _insert_bet(conn, bet_id=2, fixture_id=100)
            conn.commit()

            first = cleanup_duplicate_active_exposure(conn)
            second = cleanup_duplicate_active_exposure(conn)

            assert first == 1
            assert second == 0  # idempotent

    def test_different_selections_not_grouped(self, tmp_path):
        db_path = _make_db(tmp_path)
        with sqlite3.connect(db_path) as conn:
            _insert_bet(conn, bet_id=1, fixture_id=100, selection="Over 2.5")
            _insert_bet(conn, bet_id=2, fixture_id=100, selection="Under 2.5")
            conn.commit()

            changed = cleanup_duplicate_active_exposure(conn)

            assert changed == 0  # different selections


# ---------------------------------------------------------------------------
# C2: backfill_odds_source
# ---------------------------------------------------------------------------

class TestC2BackfillOddsSource:

    def test_backfills_deterministic_source(self, tmp_path):
        db_path = _make_db(tmp_path)
        with sqlite3.connect(db_path) as conn:
            _insert_bet(conn, bet_id=1, fixture_id=200, odds_source=None)
            _insert_odds_snapshot(conn, fixture_id=200, source="api_football")
            conn.commit()

            changed = backfill_odds_source(conn)

            assert changed == 1
            row = conn.execute(
                "SELECT odds_source FROM paper_bets WHERE id = 1"
            ).fetchone()
            assert row[0] == "api_football"

    def test_leaves_ambiguous_null(self, tmp_path):
        db_path = _make_db(tmp_path)
        with sqlite3.connect(db_path) as conn:
            _insert_bet(conn, bet_id=1, fixture_id=300, odds_source=None)
            _insert_odds_snapshot(conn, fixture_id=300, source="api_football")
            # Same fixture+market+bookmaker but different source
            conn.execute(
                """
                INSERT INTO odds_snapshots
                    (fixture_id, market_id, market_key, line, selection_key,
                     provider_selection, bookmaker_id, bookmaker_name, odds, odds_hash,
                     captured_at_utc, is_closing, source, raw_json)
                VALUES (300, 5, 'over_under', NULL, 'over', 'over', 11, '1xBet', 2.0,
                        'h2', '2026-02-07T15:00:00Z', 0, 'free_tier', '{}')
                """
            )
            conn.commit()

            changed = backfill_odds_source(conn)

            assert changed == 0  # ambiguous — 2 sources
            row = conn.execute(
                "SELECT odds_source FROM paper_bets WHERE id = 1"
            ).fetchone()
            assert row[0] is None

    def test_leaves_unmatched_null(self, tmp_path):
        db_path = _make_db(tmp_path)
        with sqlite3.connect(db_path) as conn:
            _insert_bet(conn, bet_id=1, fixture_id=400, odds_source=None)
            # No odds_snapshot for fixture 400
            conn.commit()

            changed = backfill_odds_source(conn)

            assert changed == 0
            row = conn.execute(
                "SELECT odds_source FROM paper_bets WHERE id = 1"
            ).fetchone()
            assert row[0] is None

    def test_does_not_overwrite_existing(self, tmp_path):
        db_path = _make_db(tmp_path)
        with sqlite3.connect(db_path) as conn:
            _insert_bet(conn, bet_id=1, fixture_id=500, odds_source="betfair_exchange")
            _insert_odds_snapshot(conn, fixture_id=500, source="api_football")
            conn.commit()

            changed = backfill_odds_source(conn)

            assert changed == 0
            row = conn.execute(
                "SELECT odds_source FROM paper_bets WHERE id = 1"
            ).fetchone()
            assert row[0] == "betfair_exchange"  # not overwritten

    def test_idempotent(self, tmp_path):
        db_path = _make_db(tmp_path)
        with sqlite3.connect(db_path) as conn:
            _insert_bet(conn, bet_id=1, fixture_id=600, odds_source=None)
            _insert_odds_snapshot(conn, fixture_id=600, source="free_tier")
            conn.commit()

            first = backfill_odds_source(conn)
            second = backfill_odds_source(conn)

            assert first == 1
            assert second == 0  # idempotent


# ---------------------------------------------------------------------------
# Dry-run mode
# ---------------------------------------------------------------------------

class TestDryRun:

    def test_dry_run_does_not_mutate_db(self, tmp_path, monkeypatch):
        """--dry-run must report changes without persisting them."""
        db_path = _make_db(tmp_path)
        with sqlite3.connect(db_path) as conn:
            # C1 scenario: 2 active duplicates
            _insert_bet(conn, bet_id=1, fixture_id=100, execution_status="executed")
            _insert_bet(conn, bet_id=2, fixture_id=100, execution_status="executed")
            # C2 scenario: missing odds_source with deterministic match
            _insert_bet(conn, bet_id=3, fixture_id=200, odds_source=None)
            _insert_odds_snapshot(conn, fixture_id=200, source="api_football")
            conn.commit()

        monkeypatch.setattr("sys.argv", [
            "cleanup_paper_bets_legacy.py", "--db", str(db_path), "--dry-run",
        ])
        main()

        # Verify nothing changed
        with sqlite3.connect(db_path) as conn:
            statuses = conn.execute(
                "SELECT id, execution_status FROM paper_bets ORDER BY id"
            ).fetchall()
            assert statuses[0] == (1, "executed")
            assert statuses[1] == (2, "executed")  # NOT skipped
            src = conn.execute(
                "SELECT odds_source FROM paper_bets WHERE id = 3"
            ).fetchone()
            assert src[0] is None  # NOT backfilled

    def test_normal_mode_persists_changes(self, tmp_path, monkeypatch):
        """Without --dry-run, changes must persist."""
        db_path = _make_db(tmp_path)
        with sqlite3.connect(db_path) as conn:
            _insert_bet(conn, bet_id=1, fixture_id=100, execution_status="executed")
            _insert_bet(conn, bet_id=2, fixture_id=100, execution_status="executed")
            _insert_bet(conn, bet_id=3, fixture_id=200, odds_source=None)
            _insert_odds_snapshot(conn, fixture_id=200, source="api_football")
            conn.commit()

        monkeypatch.setattr("sys.argv", [
            "cleanup_paper_bets_legacy.py", "--db", str(db_path),
        ])
        main()

        with sqlite3.connect(db_path) as conn:
            statuses = conn.execute(
                "SELECT id, execution_status FROM paper_bets ORDER BY id"
            ).fetchall()
            assert statuses[0] == (1, "executed")  # canonical kept
            assert statuses[1] == (2, "skipped")   # neutralized
            src = conn.execute(
                "SELECT odds_source FROM paper_bets WHERE id = 3"
            ).fetchone()
            assert src[0] == "api_football"  # backfilled
