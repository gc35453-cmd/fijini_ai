"""Unit tests for scripts.opportunity_scanner_feasibility (read-only, no prod DB)."""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import opportunity_scanner_feasibility as feas


def _seed_db(path: Path) -> None:
    con = sqlite3.connect(path)
    con.executescript("""
        CREATE TABLE odds_snapshots (
            id INTEGER PRIMARY KEY,
            fixture_id INTEGER,
            market_id INTEGER,
            market_key TEXT,
            line REAL,
            selection_key TEXT,
            provider_selection TEXT,
            bookmaker_id INTEGER,
            bookmaker_name TEXT,
            odds REAL,
            odds_hash TEXT,
            captured_at_utc TEXT,
            is_closing INTEGER,
            source TEXT,
            raw_json TEXT
        );
        CREATE TABLE fixtures_results (
            fixture_id INTEGER PRIMARY KEY,
            league_id INTEGER,
            season INTEGER,
            kickoff_utc TEXT,
            home_team TEXT,
            away_team TEXT,
            status TEXT,
            goals_home INTEGER,
            goals_away INTEGER,
            updated_at_utc TEXT
        );
        """)
    cur = con.cursor()
    fixtures = [(1000, 78), (1001, 78), (1002, 140), (1003, 39)]
    for fid, lid in fixtures:
        cur.execute(
            "INSERT INTO fixtures_results (fixture_id, league_id, season, kickoff_utc, status, goals_home, goals_away) "
            "VALUES (?,?,?,?,?,?,?)",
            (fid, lid, 2025, "2026-04-15T18:00:00Z", "FT", 1, 1),
        )

    rows: list[tuple] = []

    def add(
        fid, mid, mkey, line, sel, bid, bname, odds, src, ts="2026-04-15T17:00:00Z"
    ):
        rows.append(
            (fid, mid, mkey, line, sel, sel, bid, bname, odds, "h", ts, 0, src, "{}")
        )

    # Pinnacle reference via api_football (M1 + M5) for fixtures 1000–1003
    for fid in (1000, 1001, 1002, 1003):
        for sel, odds in [("home", 2.10), ("draw", 3.40), ("away", 3.80)]:
            add(fid, 1, "match_1x2", None, sel, 4, "Pinnacle", odds, "api_football")
        for sel, odds in [("over", 1.90), ("under", 1.95)]:
            add(fid, 5, "ou_2_5", 2.5, sel, 4, "Pinnacle", odds, "api_football")

    # 1xBet executable (60 fixtures equivalent? we just need >=10 fixtures threshold)
    # Repeat the same 4 fixtures but mark 1xBet rows to imitate cover ratio
    for fid in (1000, 1001, 1002, 1003):
        for sel, odds in [("home", 2.20), ("draw", 3.30), ("away", 3.90)]:
            add(fid, 1, "match_1x2", None, sel, 11, "1xBet", odds, "api_football")
        for sel, odds in [("over", 2.00), ("under", 1.85)]:
            add(fid, 5, "ou_2_5", 2.5, sel, 11, "1xBet", odds, "api_football")

    # Bet365 executable on 1 fixture only — below TIER_2 threshold
    add(1000, 1, "match_1x2", None, "home", 8, "Bet365", 2.15, "api_football")

    # Betfair Exchange reference on 2 fixtures
    for fid in (1000, 1001):
        for sel, odds in [("home", 2.12), ("draw", 3.45), ("away", 3.75)]:
            add(
                fid,
                1,
                "match_1x2",
                None,
                sel,
                100,
                "Betfair Exchange",
                odds,
                "betfair_exchange",
            )
        for sel, odds in [("over", 1.92), ("under", 1.93)]:
            add(
                fid,
                5,
                "ou_2_5",
                2.5,
                sel,
                100,
                "Betfair Exchange",
                odds,
                "betfair_exchange",
            )

    cur.executemany(
        "INSERT INTO odds_snapshots ("
        "fixture_id, market_id, market_key, line, selection_key, provider_selection, "
        "bookmaker_id, bookmaker_name, odds, odds_hash, captured_at_utc, is_closing, source, raw_json"
        ") VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        rows,
    )
    con.commit()
    con.close()


@pytest.fixture()
def seeded_db(tmp_path: Path) -> Path:
    db = tmp_path / "feas_test.db"
    _seed_db(db)
    return db


def test_open_ro_blocks_writes(seeded_db: Path) -> None:
    con = feas._open_ro(str(seeded_db))
    assert feas._writes_blocked(con) is True


def test_out_dir_outside_audit_artifacts_rejected(
    seeded_db: Path, tmp_path: Path
) -> None:
    bad = tmp_path / "not_audit"
    with pytest.raises(ValueError, match="docs/audit_artifacts"):
        feas.run(str(seeded_db), bad, since=None)


def test_source_and_bookmaker_aggregation(seeded_db: Path) -> None:
    con = feas._open_ro(str(seeded_db))
    sources = feas._sources(con)
    names = {r["source"] for r in sources}
    assert {"api_football", "betfair_exchange"}.issubset(names)
    bookmakers = feas._bookmaker_coverage(con, since=None)
    bm_keys = {(r["source"], r["bookmaker_id"]) for r in bookmakers}
    assert ("api_football", 4) in bm_keys
    assert ("api_football", 11) in bm_keys
    assert ("betfair_exchange", 100) in bm_keys


def test_market_coverage_includes_m1_m5(seeded_db: Path) -> None:
    con = feas._open_ro(str(seeded_db))
    markets = feas._market_coverage(con, since=None)
    keys = {(r["source"], r["market_id"]) for r in markets}
    assert ("api_football", 1) in keys
    assert ("api_football", 5) in keys
    assert ("betfair_exchange", 1) in keys


def test_mapping_completeness_detects_gaps(seeded_db: Path, tmp_path: Path) -> None:
    # introduce a row with NULL selection_key
    con_w = sqlite3.connect(seeded_db)
    con_w.execute(
        "INSERT INTO odds_snapshots (fixture_id, market_id, market_key, line, selection_key, "
        "provider_selection, bookmaker_id, bookmaker_name, odds, odds_hash, captured_at_utc, "
        "is_closing, source, raw_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            1000,
            1,
            "match_1x2",
            None,
            None,
            None,
            4,
            "Pinnacle",
            2.0,
            "x",
            "2026-04-15T17:00:00Z",
            0,
            "api_football",
            "{}",
        ),
    )
    con_w.commit()
    con_w.close()
    con = feas._open_ro(str(seeded_db))
    m = feas._mapping_completeness(con, since=None)
    assert m["missing_selection_key"] >= 1
    assert m["mapping_confidence_pct"] < 100.0


def test_tier_recommendation_logic(seeded_db: Path) -> None:
    con = feas._open_ro(str(seeded_db))
    bookmakers = feas._bookmaker_coverage(con, since=None)
    recs = feas._tier_recommendation(bookmakers)
    by_id = {r["bookmaker_id"]: r for r in recs}
    assert by_id[4]["tier"] == "REFERENCE_ONLY"
    assert by_id[11]["tier"] == "TIER_2_SHADOW_ONLY"
    # Bet365 only 1 fixture → TIER_3_BLOCKED
    assert by_id[8]["tier"] == "TIER_3_BLOCKED"


def test_full_run_writes_artifacts(
    seeded_db: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(ROOT)
    out_dir = ROOT / "docs/audit_artifacts"
    result = feas.run(str(seeded_db), out_dir, since=None)
    jpath = Path(result["json"])
    mpath = Path(result["md"])
    try:
        assert jpath.exists()
        assert mpath.exists()
        payload = json.loads(jpath.read_text())
        assert payload["go_decision"]["decision"] in {
            "GO_SPEC_ONLY",
            "GO_IMPLEMENT_SHADOW_SCANNER",
            "NEEDS_ODDS_SOURCE",
            "NEEDS_MAPPING",
        }
        # The seed has Pinnacle × 1xBet overlap on M1 (4 fx) and M5 (4 fx)
        ov = payload["reference_executable_overlap_apif_pinnacle"]
        m1_1xbet = [r for r in ov if r["bookmaker_id"] == 11 and r["market_id"] == 1]
        assert m1_1xbet and m1_1xbet[0]["overlapping_fixtures"] == 4
    finally:
        if jpath.exists():
            jpath.unlink()
        if mpath.exists():
            mpath.unlink()
