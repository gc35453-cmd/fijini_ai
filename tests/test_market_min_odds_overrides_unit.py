"""Tests for MARKET_MIN_ODDS_OVERRIDES (Option B: per-market min_odds)."""
import sqlite3
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.papertrade_value_signals import (  # noqa: E402
    _fetch_pick_candidates,
    ensure_paper_bets_schema,
    pick_paper_bets,
)


def _create_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE prematch_value_signals (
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
            note TEXT
        );
        """
    )
    conn.execute(
        """
        CREATE TABLE fixtures_results (
            fixture_id INTEGER PRIMARY KEY,
            status TEXT NOT NULL,
            goals_home INTEGER,
            goals_away INTEGER,
            kickoff_utc TEXT
        );
        """
    )
    conn.commit()


SNAPSHOT = "2026-04-10"

# Three candidates covering the required test scenarios:
#   M5 odd=1.75  → must be excluded by override (odd < 2.00)
#   M5 odd=2.05  → must pass (odd >= 2.00)
#   M1 odd=1.75  → must pass (no override for M1, respects global min_odds)
CANDIDATES = [
    # (fixture_id, market_id, market_name, selection, odd_exec, edge, ev_market, p_ref_novig)
    (2001, 5, "Goals Over/Under", "Over 2.5", 1.75, 0.10, 0.10, 0.55),
    (2002, 5, "Goals Over/Under", "Under 2.5", 2.05, 0.08, 0.08, 0.50),
    (2003, 1, "Match Winner", "Home", 1.75, 0.12, 0.12, 0.60),
]


def _seed(conn: sqlite3.Connection) -> None:
    for fid, mid, mname, sel, odd, edge, ev, p_ref in CANDIDATES:
        conn.execute(
            """
            INSERT INTO fixtures_results (fixture_id, status, goals_home, goals_away, kickoff_utc)
            VALUES (?, 'NS', NULL, NULL, '2026-04-10T15:00:00+00:00')
            """,
            (fid,),
        )
        conn.execute(
            """
            INSERT INTO prematch_value_signals (
                snapshot_date, fixture_id, market_id, market_name, selection,
                bookmaker_exec_id, bookmaker_exec_name, odd_exec,
                fair_odds, edge, ev_market, kickoff_utc, status, p_ref_novig, note
            ) VALUES (?, ?, ?, ?, ?, 11, '1xBet', ?, 1.80, ?, ?, '2026-04-10T15:00:00+00:00', 'NS', ?, NULL)
            """,
            (SNAPSHOT, fid, mid, mname, sel, odd, edge, ev, p_ref),
        )
    conn.commit()


# ── Test 1: M5 odd=1.75 excluded even though global min_odds=1.40 ──────────


def test_m5_below_override_excluded() -> None:
    """M5 candidate with odd_exec=1.75 is excluded by the 2.00 override."""
    with tempfile.NamedTemporaryFile(suffix=".db") as tf:
        with sqlite3.connect(tf.name) as conn:
            _create_schema(conn)
            _seed(conn)

            rows = _fetch_pick_candidates(
                conn,
                snapshot_date=SNAPSHOT,
                market_id=None,
                min_edge=0.0,
                min_ev=0.0,
                only_complete_baseline=True,
                include_incomplete=False,
                limit=10,
                min_odds=1.40,
                max_odds=8.0,
            )
            fixture_ids = [r["fixture_id"] for r in rows]
            # M5 odd=1.75 (fixture 2001) must NOT appear
            assert 2001 not in fixture_ids


# ── Test 2: M5 odd=2.05 still passes ────────────────────────────────────────


def test_m5_above_override_passes(monkeypatch: pytest.MonkeyPatch) -> None:
    """M5 candidate with odd_exec=2.05 passes the 2.00 override.

    Test subject is M5 as a min_odds-override example. Since M5 is in
    PICK_EXCLUDED_MARKET_IDS, patch it back to (31,) to preserve test intent.
    """
    monkeypatch.setattr(
        "scripts.papertrade_value_signals.PICK_EXCLUDED_MARKET_IDS", (31,)
    )
    with tempfile.NamedTemporaryFile(suffix=".db") as tf:
        with sqlite3.connect(tf.name) as conn:
            _create_schema(conn)
            _seed(conn)

            rows = _fetch_pick_candidates(
                conn,
                snapshot_date=SNAPSHOT,
                market_id=None,
                min_edge=0.0,
                min_ev=0.0,
                only_complete_baseline=True,
                include_incomplete=False,
                limit=10,
                min_odds=1.40,
                max_odds=8.0,
            )
            fixture_ids = [r["fixture_id"] for r in rows]
            # M5 odd=2.05 (fixture 2002) must appear
            assert 2002 in fixture_ids


# ── Test 3: Other market with odd=1.75 respects only global min_odds ────────


def test_other_market_not_affected() -> None:
    """M1 candidate with odd_exec=1.75 passes — override only applies to M5."""
    with tempfile.NamedTemporaryFile(suffix=".db") as tf:
        with sqlite3.connect(tf.name) as conn:
            _create_schema(conn)
            _seed(conn)

            rows = _fetch_pick_candidates(
                conn,
                snapshot_date=SNAPSHOT,
                market_id=None,
                min_edge=0.0,
                min_ev=0.0,
                only_complete_baseline=True,
                include_incomplete=False,
                limit=10,
                min_odds=1.40,
                max_odds=8.0,
            )
            fixture_ids = [r["fixture_id"] for r in rows]
            # M1 odd=1.75 (fixture 2003) must appear
            assert 2003 in fixture_ids


# ── Test 4: Full pick_paper_bets funnel respects the override ────────────────


def test_pick_paper_bets_funnel_excludes_m5_favorite(monkeypatch) -> None:
    """End-to-end: pick_paper_bets does not insert M5 odd=1.75 picks.

    Test subject is the min_odds override, not market exclusion. Since M5 is
    in PICK_EXCLUDED_MARKET_IDS, patch it back to (31,) to preserve test intent.
    """
    # Disable small-bankroll market filter so M1 and M5 both participate
    monkeypatch.setattr(
        "backend.papertrade_scope.SMALL_BANKROLL_THRESHOLD_EUR", 0.0
    )
    monkeypatch.setattr(
        "scripts.papertrade_value_signals.PICK_EXCLUDED_MARKET_IDS", (31,)
    )
    with tempfile.NamedTemporaryFile(suffix=".db") as tf:
        with sqlite3.connect(tf.name) as conn:
            _create_schema(conn)
            ensure_paper_bets_schema(conn)
            _seed(conn)

            out = pick_paper_bets(
                conn,
                snapshot_date=SNAPSHOT,
                market_id=None,
                min_edge=0.0,
                min_ev=0.0,
                only_complete_baseline=True,
                include_incomplete=False,
                limit=10,
                min_odds=1.40,
                max_odds=8.0,
            )
            picked = conn.execute(
                "SELECT fixture_id, market_id, odd_exec FROM paper_bets"
            ).fetchall()
            picked_fixtures = {r[0] for r in picked}

            # M5 odd=1.75 must NOT be picked
            assert 2001 not in picked_fixtures
            # M5 odd=2.05 and M1 odd=1.75 should be picked
            assert 2002 in picked_fixtures
            assert 2003 in picked_fixtures


# ── Test 5: Override is a no-op when global min_odds is already higher ───────


def test_override_noop_when_global_higher() -> None:
    """If caller passes min_odds=2.50, the M5 override (2.00) adds nothing."""
    with tempfile.NamedTemporaryFile(suffix=".db") as tf:
        with sqlite3.connect(tf.name) as conn:
            _create_schema(conn)
            _seed(conn)

            rows = _fetch_pick_candidates(
                conn,
                snapshot_date=SNAPSHOT,
                market_id=None,
                min_edge=0.0,
                min_ev=0.0,
                only_complete_baseline=True,
                include_incomplete=False,
                limit=10,
                min_odds=2.50,
                max_odds=8.0,
            )
            # All three candidates have odds < 2.50, so none should pass
            assert len(rows) == 0
