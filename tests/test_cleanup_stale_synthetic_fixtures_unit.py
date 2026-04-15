"""Tests for scripts/cleanup_stale_synthetic_fixtures.py."""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.cleanup_stale_synthetic_fixtures import (
    SYNTHETIC_THRESHOLD,
    _team_tokens,
    _tokens_match,
    build_canonical_index,
    resolve_stale_mapping,
    run,
)


# ---------- normalization unit tests ----------

def test_team_tokens_strips_diacritics_and_noise():
    assert _team_tokens("FC Köln") == frozenset({"koln"})
    assert _team_tokens("1. FC Köln") == frozenset({"koln"})
    assert _team_tokens("Atlético Madrid") == frozenset({"atletico", "madrid"})
    assert _team_tokens(None) == frozenset()
    assert _team_tokens("") == frozenset()


def test_tokens_match_subset_logic():
    assert _tokens_match(frozenset({"psv"}), frozenset({"psv", "eindhoven"}))
    assert _tokens_match(frozenset({"heracles"}), frozenset({"heracles", "almelo"}))
    assert _tokens_match(frozenset({"valencia"}), frozenset({"valencia"}))
    assert not _tokens_match(frozenset({"psv"}), frozenset({"ajax"}))
    assert not _tokens_match(frozenset(), frozenset({"valencia"}))


# ---------- integration tests with in-memory db ----------

def _make_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE fixtures_results (
            fixture_id INTEGER PRIMARY KEY,
            league_id INTEGER NOT NULL,
            season INTEGER NOT NULL,
            kickoff_utc TEXT NOT NULL,
            home_team TEXT NOT NULL,
            away_team TEXT NOT NULL,
            status TEXT NOT NULL,
            goals_home INTEGER, goals_away INTEGER,
            updated_at_utc TEXT NOT NULL
        );
        CREATE TABLE odds_snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            fixture_id INTEGER NOT NULL,
            market_id INTEGER NOT NULL,
            market_key TEXT NOT NULL,
            line REAL,
            selection_key TEXT NOT NULL,
            provider_selection TEXT NOT NULL,
            bookmaker_id INTEGER NOT NULL,
            bookmaker_name TEXT,
            odds REAL NOT NULL,
            odds_hash TEXT,
            captured_at_utc TEXT NOT NULL,
            is_closing INTEGER NOT NULL DEFAULT 0,
            source TEXT NOT NULL,
            raw_json TEXT NOT NULL,
            UNIQUE(fixture_id, market_id, line, selection_key, provider_selection, bookmaker_id, source)
        );
        CREATE TABLE prematch_value_signals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            snapshot_date TEXT NOT NULL,
            fixture_id INTEGER NOT NULL,
            league_id INTEGER NOT NULL,
            season INTEGER NOT NULL,
            kickoff_utc TEXT, home_team TEXT, away_team TEXT, status TEXT,
            goals_home INTEGER, goals_away INTEGER,
            market_id INTEGER NOT NULL,
            market_name TEXT NOT NULL,
            selection TEXT NOT NULL,
            bookmaker_ref_id INTEGER NOT NULL,
            bookmaker_ref_name TEXT NOT NULL,
            bookmaker_exec_id INTEGER NOT NULL,
            bookmaker_exec_name TEXT NOT NULL,
            odd_ref REAL, odd_exec REAL NOT NULL,
            p_ref_raw REAL, p_ref_novig REAL, fair_odds REAL,
            edge REAL, ev_market REAL,
            outcome INTEGER,
            computed_at_utc TEXT NOT NULL,
            note TEXT,
            UNIQUE(snapshot_date, fixture_id, market_id, selection, bookmaker_ref_id, bookmaker_exec_id)
        );
        CREATE TABLE fixture_statistics (
            fixture_id INTEGER NOT NULL,
            team_id INTEGER NOT NULL,
            team_name TEXT NOT NULL,
            shots_on_goal INTEGER, total_shots INTEGER,
            ball_possession REAL, corner_kicks INTEGER,
            yellow_cards INTEGER, red_cards INTEGER,
            expected_goals REAL, pass_accuracy REAL,
            ingested_at_utc TEXT NOT NULL,
            PRIMARY KEY (fixture_id, team_id)
        );
        CREATE TABLE paper_bets (
            id INTEGER PRIMARY KEY,
            snapshot_date TEXT NOT NULL,
            fixture_id INTEGER NOT NULL,
            market_id INTEGER NOT NULL,
            market_name TEXT NOT NULL,
            selection TEXT NOT NULL,
            bookmaker_exec_id INTEGER NOT NULL,
            bookmaker_exec_name TEXT NOT NULL,
            odd_exec REAL NOT NULL,
            kickoff_utc TEXT,
            picked_at_utc TEXT NOT NULL,
            result INTEGER,
            execution_status TEXT DEFAULT 'pending_execution',
            UNIQUE(snapshot_date, fixture_id, market_id, selection)
        );
        """
    )


def _insert_fixture(conn, fid, lg, season, date_iso, home, away):
    conn.execute(
        "INSERT INTO fixtures_results (fixture_id, league_id, season, kickoff_utc, home_team, away_team, status, updated_at_utc) "
        "VALUES (?,?,?,?,?,?,?,?)",
        (fid, lg, season, date_iso, home, away, "FT", "2026-01-01T00:00:00Z"),
    )


def _seed_basic(conn):
    # canonical
    _insert_fixture(conn, 1001, 88, 2023, "2023-08-12T18:00:00+00:00", "Ajax", "Heracles")
    _insert_fixture(conn, 1002, 88, 2023, "2023-08-12T14:30:00+00:00", "PSV Eindhoven", "Utrecht")
    _insert_fixture(conn, 1003, 140, 2023, "2023-08-11T20:00:00+00:00", "Sevilla", "Valencia")
    # stale (synthetic)
    _insert_fixture(conn, 9230812194204, 88, 2023, "2023-08-12T18:00:00Z", "Ajax", "Heracles Almelo")
    _insert_fixture(conn, 9230812197199, 88, 2023, "2023-08-12T14:30:00Z", "PSV", "FC Utrecht")
    _insert_fixture(conn, 9230812532798, 140, 2023, "2023-08-12T20:00:00Z", "Valencia", "Mallorca")  # unresolved
    # stale with day-1 offset (canonical Sevilla-Valencia is 2023-08-11)
    _insert_fixture(conn, 9230812536532, 140, 2023, "2023-08-12T00:00:00Z", "Sevilla", "Valencia")


def test_resolve_basic_token_subset_and_date_window(tmp_path):
    db = tmp_path / "t.db"
    conn = sqlite3.connect(str(db))
    _make_schema(conn)
    _seed_basic(conn)
    conn.commit()

    idx = build_canonical_index(conn)
    resolved, unresolved = resolve_stale_mapping(conn, idx)
    assert resolved[9230812194204] == 1001  # Heracles Almelo -> Heracles
    assert resolved[9230812197199] == 1002  # PSV / FC Utrecht
    assert resolved[9230812536532] == 1003  # +1 day window match
    assert 9230812532798 not in resolved
    assert any(fid == 9230812532798 for fid, _ in unresolved)
    conn.close()


def test_full_run_repoints_and_deletes(tmp_path):
    db = tmp_path / "t.db"
    conn = sqlite3.connect(str(db))
    _make_schema(conn)
    _seed_basic(conn)
    # downstream rows on a stale fixture
    conn.execute(
        "INSERT INTO odds_snapshots (fixture_id, market_id, market_key, line, selection_key, provider_selection, bookmaker_id, odds, captured_at_utc, source, raw_json) "
        "VALUES (?,1,'1x2',NULL,'home','Home',6,2.0,'2023-08-10T00:00:00Z','test','{}')",
        (9230812194204,),
    )
    conn.execute(
        "INSERT INTO prematch_value_signals (snapshot_date, fixture_id, league_id, season, market_id, market_name, selection, bookmaker_ref_id, bookmaker_ref_name, bookmaker_exec_id, bookmaker_exec_name, odd_exec, computed_at_utc) "
        "VALUES ('2023-08-10',?,88,2023,1,'1x2','Home',4,'pinnacle',6,'1xbet',2.0,'2023-08-10T00:00:00Z')",
        (9230812194204,),
    )
    conn.execute(
        "INSERT INTO paper_bets (snapshot_date, fixture_id, market_id, market_name, selection, bookmaker_exec_id, bookmaker_exec_name, odd_exec, picked_at_utc, result) "
        "VALUES ('2023-08-10',?,1,'1x2','Home',6,'1xbet',2.0,'2023-08-10T00:00:00Z',1)",
        (9230812194204,),
    )
    conn.execute(
        "INSERT INTO fixture_statistics (fixture_id, team_id, team_name, shots_on_goal, total_shots, ball_possession, ingested_at_utc) "
        "VALUES (?,194,'Ajax',0,0,50.0,'2023-08-10T00:00:00Z')",
        (9230812194204,),
    )
    conn.commit()
    conn.close()

    rc = run(db, dry_run=False, verbose=False)
    assert rc == 0

    conn = sqlite3.connect(str(db))
    # repointed
    assert conn.execute("SELECT fixture_id FROM odds_snapshots").fetchone()[0] == 1001
    assert conn.execute("SELECT fixture_id FROM prematch_value_signals").fetchone()[0] == 1001
    assert conn.execute("SELECT fixture_id, result FROM paper_bets").fetchone() == (1001, 1)
    # fstats placeholder deleted
    assert conn.execute("SELECT COUNT(*) FROM fixture_statistics").fetchone()[0] == 0
    # reconciled stale fixture deleted; unresolved stale fixture remains
    remaining_stale = conn.execute(
        "SELECT fixture_id FROM fixtures_results WHERE fixture_id >= ?", (SYNTHETIC_THRESHOLD,)
    ).fetchall()
    assert remaining_stale == [(9230812532798,)]
    conn.close()


def test_idempotent_second_run(tmp_path):
    db = tmp_path / "t.db"
    conn = sqlite3.connect(str(db))
    _make_schema(conn)
    _seed_basic(conn)
    conn.commit()
    conn.close()

    assert run(db, dry_run=False, verbose=False) == 0
    # second run must be a no-op
    conn = sqlite3.connect(str(db))
    before = conn.execute("SELECT COUNT(*) FROM fixtures_results").fetchone()[0]
    conn.close()
    assert run(db, dry_run=False, verbose=False) == 0
    conn = sqlite3.connect(str(db))
    after = conn.execute("SELECT COUNT(*) FROM fixtures_results").fetchone()[0]
    conn.close()
    assert before == after


def test_dry_run_does_not_modify(tmp_path):
    db = tmp_path / "t.db"
    conn = sqlite3.connect(str(db))
    _make_schema(conn)
    _seed_basic(conn)
    conn.commit()
    fixtures_before = conn.execute("SELECT COUNT(*) FROM fixtures_results").fetchone()[0]
    conn.close()

    assert run(db, dry_run=True, verbose=False) == 0
    conn = sqlite3.connect(str(db))
    fixtures_after = conn.execute("SELECT COUNT(*) FROM fixtures_results").fetchone()[0]
    conn.close()
    assert fixtures_before == fixtures_after


def test_unique_collision_drops_stale_row(tmp_path):
    db = tmp_path / "t.db"
    conn = sqlite3.connect(str(db))
    _make_schema(conn)
    _seed_basic(conn)
    # both stale and canonical have an identical odds row
    # NOTE: line must be non-NULL — sqlite UNIQUE treats NULLs as distinct
    common = dict(
        market_id=1, market_key="ou", line=2.5, selection_key="over",
        provider_selection="Over 2.5", bookmaker_id=6, odds=2.0,
        captured_at="2023-08-10T00:00:00Z", source="test",
    )
    for fid in (1001, 9230812194204):
        conn.execute(
            "INSERT INTO odds_snapshots (fixture_id, market_id, market_key, line, selection_key, provider_selection, bookmaker_id, odds, captured_at_utc, source, raw_json) "
            "VALUES (?,?,?,?,?,?,?,?,?,?, '{}')",
            (fid, common["market_id"], common["market_key"], common["line"],
             common["selection_key"], common["provider_selection"],
             common["bookmaker_id"], common["odds"], common["captured_at"], common["source"]),
        )
    conn.commit()
    conn.close()

    assert run(db, dry_run=False, verbose=False) == 0

    conn = sqlite3.connect(str(db))
    rows = conn.execute("SELECT fixture_id FROM odds_snapshots").fetchall()
    # only the canonical row survives — stale was dropped on collision
    assert rows == [(1001,)]
    conn.close()


def test_open_bet_on_stale_aborts(tmp_path):
    db = tmp_path / "t.db"
    conn = sqlite3.connect(str(db))
    _make_schema(conn)
    _seed_basic(conn)
    conn.execute(
        "INSERT INTO paper_bets (snapshot_date, fixture_id, market_id, market_name, selection, bookmaker_exec_id, bookmaker_exec_name, odd_exec, picked_at_utc, result, execution_status) "
        "VALUES ('2023-08-10',?,1,'1x2','Home',6,'1xbet',2.0,'2023-08-10T00:00:00Z',NULL,'pending_execution')",
        (9230812194204,),
    )
    conn.commit()
    conn.close()

    with pytest.raises(SystemExit):
        run(db, dry_run=False, verbose=False)
