"""Tests for provider-identity guardrails.

Covers the three preventive layers added after the 2026-04 cutover cleanup:
  1. odds_snapshots source-priority skip (free_tier + api_football twins)
  2. fixtures_results synthetic fixture_id rejection in api_football mode
  3. audit_provider_identity_integrity --fail-on-active smoke exit code
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.services.odds_snapshots_service import (  # noqa: E402
    _higher_priority_sources_for,
    _lower_priority_sources_for,
    ensure_odds_snapshots_schema,
    persist_odds_snapshots,
)
from scripts.ingest_fixtures_results import (  # noqa: E402
    SYNTHETIC_FIXTURE_ID_THRESHOLD,
    create_table_and_indexes,
    upsert_fixture_result,
)


# ---------- guardrail 1: odds_snapshots source priority ----------

def _odds_row(fixture_id: int, source: str, odds: float = 2.0) -> dict:
    return {
        "fixture_id": fixture_id,
        "market_id": 1,
        "market_key": "match_1x2",
        "line": None,
        "selection_key": "home",
        "provider_selection": "Home",
        "bookmaker_id": 6,
        "bookmaker_name": "1xBet",
        "odds": odds,
        "source": source,
        "raw_json": "{}",
    }


def test_source_priority_table_says_apifootball_beats_free_tier():
    assert _higher_priority_sources_for("free_tier") == ("api_football",)
    assert _higher_priority_sources_for("api_football") == ()
    # Sources outside any group: no priority applies (pinnacle/betfair etc.)
    assert _higher_priority_sources_for("pinnacle_fdc") == ()
    assert _higher_priority_sources_for("betfair_exchange") == ()


def test_source_priority_lower_lookup_is_symmetric():
    # The authoritative source knows about its lower-priority legacy peers.
    assert _lower_priority_sources_for("api_football") == ("free_tier",)
    # Legacy source has no lower-priority peers (it's the floor of the group).
    assert _lower_priority_sources_for("free_tier") == ()
    # Out-of-group sources stay independent in both directions.
    assert _lower_priority_sources_for("pinnacle_fdc") == ()
    assert _lower_priority_sources_for("betfair_exchange") == ()


def test_persist_skips_free_tier_when_apifootball_twin_exists():
    conn = sqlite3.connect(":memory:")
    ensure_odds_snapshots_schema(conn)
    # authoritative row first
    r1 = persist_odds_snapshots(
        conn=conn,
        rows=[_odds_row(1001, "api_football", 2.10)],
        captured_at_utc="2026-04-13T10:00:00Z",
        is_closing=False,
    )
    assert r1["inserted"] == 1
    assert r1["source_priority_skipped"] == 0

    # semantic twin under free_tier — must be skipped
    r2 = persist_odds_snapshots(
        conn=conn,
        rows=[_odds_row(1001, "free_tier", 2.05)],
        captured_at_utc="2026-04-13T10:01:00Z",
        is_closing=False,
    )
    assert r2["inserted"] == 0
    assert r2["source_priority_skipped"] == 1

    counts = {
        row[0]: row[1]
        for row in conn.execute("SELECT source, COUNT(*) FROM odds_snapshots GROUP BY source")
    }
    assert counts == {"api_football": 1}


def test_persist_evicts_free_tier_when_apifootball_arrives_afterwards():
    """Reversed-order path: free_tier ingested first, api_football comes next.

    This is the hole the initial guardrail missed — before the fix the two
    rows coexisted silently. After the fix the incoming api_football row
    deletes any lower-priority twin in the same transaction.
    """
    conn = sqlite3.connect(":memory:")
    ensure_odds_snapshots_schema(conn)
    r1 = persist_odds_snapshots(
        conn=conn,
        rows=[_odds_row(4004, "free_tier", 1.95)],
        captured_at_utc="2026-04-12T09:00:00Z",
        is_closing=False,
    )
    assert r1["inserted"] == 1
    assert r1["source_priority_evicted"] == 0

    r2 = persist_odds_snapshots(
        conn=conn,
        rows=[_odds_row(4004, "api_football", 2.00)],
        captured_at_utc="2026-04-13T09:00:00Z",
        is_closing=False,
    )
    assert r2["inserted"] == 1
    assert r2["source_priority_evicted"] == 1
    assert r2["source_priority_skipped"] == 0

    rows = conn.execute(
        "SELECT source, odds FROM odds_snapshots ORDER BY source"
    ).fetchall()
    assert rows == [("api_football", 2.00)]


def test_persist_symmetric_guardrail_is_idempotent():
    """A second api_football persist must not re-evict anything."""
    conn = sqlite3.connect(":memory:")
    ensure_odds_snapshots_schema(conn)
    persist_odds_snapshots(
        conn=conn,
        rows=[_odds_row(5005, "free_tier", 1.90)],
        captured_at_utc="2026-04-12T09:00:00Z",
        is_closing=False,
    )
    r1 = persist_odds_snapshots(
        conn=conn,
        rows=[_odds_row(5005, "api_football", 2.05)],
        captured_at_utc="2026-04-13T09:00:00Z",
        is_closing=False,
    )
    r2 = persist_odds_snapshots(
        conn=conn,
        rows=[_odds_row(5005, "api_football", 2.05)],
        captured_at_utc="2026-04-13T10:00:00Z",
        is_closing=False,
    )
    assert r1["source_priority_evicted"] == 1
    assert r2["source_priority_evicted"] == 0
    assert conn.execute("SELECT COUNT(*) FROM odds_snapshots").fetchone()[0] == 1


def test_persist_eviction_scoped_to_semantic_key_only():
    """Eviction must NOT touch free_tier rows on unrelated observations."""
    conn = sqlite3.connect(":memory:")
    ensure_odds_snapshots_schema(conn)
    # Unrelated free_tier row — different fixture
    persist_odds_snapshots(
        conn=conn,
        rows=[_odds_row(6006, "free_tier", 1.80)],
        captured_at_utc="2026-04-12T09:00:00Z",
        is_closing=False,
    )
    # Target free_tier row — will be evicted
    persist_odds_snapshots(
        conn=conn,
        rows=[_odds_row(6007, "free_tier", 1.90)],
        captured_at_utc="2026-04-12T09:00:00Z",
        is_closing=False,
    )
    # api_football arrives for 6007 only
    r = persist_odds_snapshots(
        conn=conn,
        rows=[_odds_row(6007, "api_football", 2.00)],
        captured_at_utc="2026-04-13T09:00:00Z",
        is_closing=False,
    )
    assert r["source_priority_evicted"] == 1

    survivors = sorted(
        conn.execute("SELECT fixture_id, source FROM odds_snapshots").fetchall()
    )
    assert survivors == [(6006, "free_tier"), (6007, "api_football")]


def test_persist_does_not_evict_benign_pinnacle_pair_when_apifootball_present():
    """api_football insert must not touch pinnacle_fdc / pinnacle_fdc_close
    rows on the same semantic key — they are out of the exclusive group."""
    conn = sqlite3.connect(":memory:")
    ensure_odds_snapshots_schema(conn)
    persist_odds_snapshots(
        conn=conn,
        rows=[_odds_row(7007, "pinnacle_fdc", 2.0)],
        captured_at_utc="2026-04-12T09:00:00Z",
        is_closing=False,
    )
    persist_odds_snapshots(
        conn=conn,
        rows=[_odds_row(7007, "pinnacle_fdc_close", 2.05)],
        captured_at_utc="2026-04-12T18:00:00Z",
        is_closing=True,
    )
    r = persist_odds_snapshots(
        conn=conn,
        rows=[_odds_row(7007, "api_football", 2.02)],
        captured_at_utc="2026-04-13T09:00:00Z",
        is_closing=False,
    )
    assert r["source_priority_evicted"] == 0
    assert conn.execute("SELECT COUNT(*) FROM odds_snapshots").fetchone()[0] == 3


def test_persist_allows_free_tier_when_no_apifootball_twin():
    conn = sqlite3.connect(":memory:")
    ensure_odds_snapshots_schema(conn)
    r = persist_odds_snapshots(
        conn=conn,
        rows=[_odds_row(2002, "free_tier", 1.90)],
        captured_at_utc="2026-04-13T10:00:00Z",
        is_closing=False,
    )
    assert r["inserted"] == 1
    assert r["source_priority_skipped"] == 0


def test_persist_does_not_skip_benign_pinnacle_pair():
    """pinnacle_fdc + pinnacle_fdc_close is a legitimate opening/closing pair,
    not a cutover collision. Must coexist untouched."""
    conn = sqlite3.connect(":memory:")
    ensure_odds_snapshots_schema(conn)
    r1 = persist_odds_snapshots(
        conn=conn,
        rows=[_odds_row(3003, "pinnacle_fdc", 2.0)],
        captured_at_utc="2026-04-13T10:00:00Z",
        is_closing=False,
    )
    r2 = persist_odds_snapshots(
        conn=conn,
        rows=[_odds_row(3003, "pinnacle_fdc_close", 2.05)],
        captured_at_utc="2026-04-13T12:00:00Z",
        is_closing=True,
    )
    assert r1["source_priority_skipped"] == 0
    assert r2["source_priority_skipped"] == 0
    assert conn.execute("SELECT COUNT(*) FROM odds_snapshots").fetchone()[0] == 2


# ---------- guardrail 2: fixtures_results synthetic rejection ----------

def _fixture_row(fid: int, *, home: str = "Ajax", away: str = "PSV") -> dict:
    return {
        "fixture_id": fid,
        "league_id": 88,
        "season": 2024,
        "kickoff_utc": "2024-08-10T18:00:00Z",
        "home_team": home,
        "away_team": away,
        "status": "NS",
        "goals_home": None,
        "goals_away": None,
    }


def test_upsert_rejects_synthetic_fixture_id_in_api_football_mode(monkeypatch):
    monkeypatch.setenv("DATA_SOURCE_MODE", "api_football")
    monkeypatch.delenv("ALLOW_SYNTHETIC_FIXTURE_IDS", raising=False)
    # Force the backend.config import to reflect env at call time by clearing the module.
    monkeypatch.setattr(
        "backend.config.DATA_SOURCE_MODE", "api_football", raising=False
    )
    conn = sqlite3.connect(":memory:")
    create_table_and_indexes(conn)
    with pytest.raises(ValueError, match="synthetic fixture_id"):
        upsert_fixture_result(
            conn,
            _fixture_row(SYNTHETIC_FIXTURE_ID_THRESHOLD + 1),
            updated_at_utc="2026-04-13T00:00:00Z",
        )


def test_upsert_allows_synthetic_when_free_tier_mode(monkeypatch):
    monkeypatch.setattr(
        "backend.config.DATA_SOURCE_MODE", "free_tier", raising=False
    )
    conn = sqlite3.connect(":memory:")
    create_table_and_indexes(conn)
    result = upsert_fixture_result(
        conn,
        _fixture_row(SYNTHETIC_FIXTURE_ID_THRESHOLD + 42),
        updated_at_utc="2026-04-13T00:00:00Z",
    )
    assert result == "inserted"


def test_upsert_allows_synthetic_with_override(monkeypatch):
    monkeypatch.setattr(
        "backend.config.DATA_SOURCE_MODE", "api_football", raising=False
    )
    monkeypatch.setenv("ALLOW_SYNTHETIC_FIXTURE_IDS", "1")
    conn = sqlite3.connect(":memory:")
    create_table_and_indexes(conn)
    result = upsert_fixture_result(
        conn,
        _fixture_row(SYNTHETIC_FIXTURE_ID_THRESHOLD + 7),
        updated_at_utc="2026-04-13T00:00:00Z",
    )
    assert result == "inserted"


def test_upsert_accepts_canonical_fixture_id_in_api_football_mode(monkeypatch):
    monkeypatch.setattr(
        "backend.config.DATA_SOURCE_MODE", "api_football", raising=False
    )
    monkeypatch.delenv("ALLOW_SYNTHETIC_FIXTURE_IDS", raising=False)
    conn = sqlite3.connect(":memory:")
    create_table_and_indexes(conn)
    result = upsert_fixture_result(
        conn, _fixture_row(1234567), updated_at_utc="2026-04-13T00:00:00Z"
    )
    assert result == "inserted"


# ---------- guardrail 3: audit --fail-on-active smoke ----------

def _audit_schema(conn: sqlite3.Connection) -> None:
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
            raw_json TEXT NOT NULL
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
            execution_status TEXT DEFAULT 'pending_execution'
        );
        CREATE TABLE prematch_value_signals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            snapshot_date TEXT NOT NULL,
            fixture_id INTEGER NOT NULL,
            league_id INTEGER NOT NULL,
            season INTEGER NOT NULL,
            market_id INTEGER NOT NULL,
            market_name TEXT NOT NULL,
            selection TEXT NOT NULL,
            bookmaker_ref_id INTEGER NOT NULL,
            bookmaker_ref_name TEXT NOT NULL,
            bookmaker_exec_id INTEGER NOT NULL,
            bookmaker_exec_name TEXT NOT NULL,
            odd_exec REAL NOT NULL,
            computed_at_utc TEXT NOT NULL
        );
        """
    )


def test_audit_fail_on_active_exits_zero_when_clean(tmp_path, capsys):
    from scripts.audit_provider_identity_integrity import run as audit_run

    db = tmp_path / "clean.db"
    conn = sqlite3.connect(str(db))
    _audit_schema(conn)
    conn.execute(
        "INSERT INTO fixtures_results VALUES (1,88,2024,'2024-08-10T18:00:00Z','Ajax','PSV','FT',1,0,'2026-04-13T00:00:00Z')"
    )
    conn.commit()
    conn.close()

    rc = audit_run(db, verbose=False, fail_on_active=True)
    assert rc == 0


def test_audit_fail_on_active_exits_one_when_active_bug_present(tmp_path, capsys):
    from scripts.audit_provider_identity_integrity import run as audit_run

    db = tmp_path / "dirty.db"
    conn = sqlite3.connect(str(db))
    _audit_schema(conn)
    # canonical parent fixture
    conn.execute(
        "INSERT INTO fixtures_results VALUES (1,88,2024,'2024-08-10T18:00:00Z','Ajax','PSV','FT',1,0,'2026-04-13T00:00:00Z')"
    )
    # >2 team rows on the same fixture — triggers active_bug finding
    for team_id, name in [(1, "Ajax"), (2, "PSV"), (3, "Ghost")]:
        conn.execute(
            "INSERT INTO fixture_statistics (fixture_id, team_id, team_name, ingested_at_utc) VALUES (?,?,?,?)",
            (1, team_id, name, "2026-04-13T00:00:00Z"),
        )
    conn.commit()
    conn.close()

    rc = audit_run(db, verbose=False, fail_on_active=True)
    assert rc == 1
