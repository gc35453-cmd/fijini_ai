"""Unit tests for scripts.opportunity_scanner_offline_replay (read-only)."""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.devig import power_devig
from scripts import opportunity_scanner_offline_replay as replay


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
    fixtures = [
        (2001, 78, "FT", 2, 1),  # M1 home win; M5 line=2.5 over (3 goals)
        (2002, 78, "FT", 0, 1),  # M1 away win; M5 under (1 goal)
        (2003, 140, "FT", 1, 1),  # M1 draw; M5 under (2 goals)
        (2004, 140, "NS", None, None),  # no result
    ]
    cur = con.cursor()
    for fid, lid, status, gh, ga in fixtures:
        cur.execute(
            "INSERT INTO fixtures_results (fixture_id, league_id, season, kickoff_utc, status, "
            "goals_home, goals_away) VALUES (?,?,?,?,?,?,?)",
            (fid, lid, 2025, f"2026-04-15T18:00:00Z", status, gh, ga),
        )

    rows: list[tuple] = []

    def add(
        fid,
        mid,
        mkey,
        line,
        sel,
        bid,
        bname,
        odds,
        src,
        ts="2026-04-15T17:00:00Z",
        closing=0,
    ):
        rows.append(
            (
                fid,
                mid,
                mkey,
                line,
                sel,
                sel,
                bid,
                bname,
                odds,
                "h",
                ts,
                closing,
                src,
                "{}",
            )
        )

    # Pinnacle reference api_football for all 4 fixtures, M1 + M5(2.5).
    # Choose Pinnacle odds with low overround so devig is mild.
    pin_m1 = {
        2001: (1.90, 3.60, 4.20),
        2002: (3.50, 3.40, 2.10),
        2003: (2.50, 3.10, 2.90),
        2004: (2.10, 3.30, 3.50),
    }
    pin_m5 = {
        2001: (1.85, 1.95),
        2002: (1.95, 1.85),
        2003: (2.00, 1.80),
        2004: (1.90, 1.90),
    }
    for fid, (h, d, a) in pin_m1.items():
        add(fid, 1, "match_1x2", None, "home", 4, "Pinnacle", h, "api_football")
        add(fid, 1, "match_1x2", None, "draw", 4, "Pinnacle", d, "api_football")
        add(fid, 1, "match_1x2", None, "away", 4, "Pinnacle", a, "api_football")
    for fid, (ov, un) in pin_m5.items():
        add(fid, 5, "ou_2_5", 2.5, "over", 4, "Pinnacle", ov, "api_football")
        add(fid, 5, "ou_2_5", 2.5, "under", 4, "Pinnacle", un, "api_football")

    # 1xBet executable: deliberately offers BIG edge on selected picks
    # M1 fixture 2001 home: pinnacle 1.90 → fair_prob ~0.51; offer 2.10 → edge ~+7%
    add(2001, 1, "match_1x2", None, "home", 11, "1xBet", 2.10, "api_football")
    add(2001, 1, "match_1x2", None, "draw", 11, "1xBet", 3.50, "api_football")
    add(2001, 1, "match_1x2", None, "away", 11, "1xBet", 4.00, "api_football")
    # M1 fixture 2002 away: pinnacle 2.10 → fair ~0.46; offer 2.30 → edge ~+6%
    add(2002, 1, "match_1x2", None, "home", 11, "1xBet", 3.60, "api_football")
    add(2002, 1, "match_1x2", None, "draw", 11, "1xBet", 3.40, "api_football")
    add(2002, 1, "match_1x2", None, "away", 11, "1xBet", 2.30, "api_football")
    # M5 fixture 2001 over (will win): pinnacle over 1.85 → fair ~0.52; offer 2.00 → edge ~+5%
    add(2001, 5, "ou_2_5", 2.5, "over", 11, "1xBet", 2.00, "api_football")
    add(2001, 5, "ou_2_5", 2.5, "under", 11, "1xBet", 1.85, "api_football")
    # M5 fixture 2003 (draw 1-1, total 2 → under wins): under @ 2.00 vs pin 1.80
    add(2003, 5, "ou_2_5", 2.5, "over", 11, "1xBet", 1.95, "api_football")
    add(2003, 5, "ou_2_5", 2.5, "under", 11, "1xBet", 2.00, "api_football")

    # Closing odds for fixture 2001 via api_football is_closing=1 on Pinnacle
    add(
        2001,
        1,
        "match_1x2",
        None,
        "home",
        4,
        "Pinnacle",
        1.92,
        "api_football",
        ts="2026-04-15T17:55:00Z",
        closing=1,
    )

    cur.executemany(
        "INSERT INTO odds_snapshots (fixture_id, market_id, market_key, line, selection_key, "
        "provider_selection, bookmaker_id, bookmaker_name, odds, odds_hash, captured_at_utc, "
        "is_closing, source, raw_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        rows,
    )
    con.commit()
    con.close()


@pytest.fixture()
def seeded_db(tmp_path: Path) -> Path:
    db = tmp_path / "replay_test.db"
    _seed_db(db)
    return db


def test_open_ro_blocks_writes(seeded_db: Path) -> None:
    con = replay._open_ro(str(seeded_db))
    assert replay._writes_blocked(con) is True


def test_out_dir_outside_audit_artifacts_rejected(
    seeded_db: Path, tmp_path: Path
) -> None:
    bad = tmp_path / "nope"
    with pytest.raises(ValueError, match="docs/audit_artifacts"):
        replay.run(str(seeded_db), bad, None, None, 0.04, 1.4, 8.0)


def test_power_devig_sums_to_one() -> None:
    raw = {"home": 1 / 1.90, "draw": 1 / 3.60, "away": 1 / 4.20}
    fair = power_devig(raw)
    assert abs(sum(fair.values()) - 1.0) < 1e-9


def test_m1_reference_incomplete_skipped(seeded_db: Path) -> None:
    # Add a stand-alone executable row on M1 for a fixture without reference
    con_w = sqlite3.connect(seeded_db)
    con_w.execute(
        "DELETE FROM odds_snapshots WHERE fixture_id=2004 AND bookmaker_id=4 AND selection_key='draw'"
    )
    con_w.commit()
    con_w.close()
    opps, skips = replay.detect(str(seeded_db), None, None, 0.04, 1.4, 8.0)
    assert skips.get("SIM_SKIPPED_INCOMPLETE_REFERENCE", 0) >= 1
    # No opp produced for fixture 2004 M1 (since reference incomplete)
    assert not any(o.fixture_id == 2004 and o.market_id == 1 for o in opps)


def test_m5_reference_incomplete_skipped(seeded_db: Path) -> None:
    con_w = sqlite3.connect(seeded_db)
    con_w.execute(
        "DELETE FROM odds_snapshots WHERE fixture_id=2004 AND bookmaker_id=4 AND market_id=5 AND selection_key='under'"
    )
    con_w.commit()
    con_w.close()
    opps, skips = replay.detect(str(seeded_db), None, None, 0.04, 1.4, 8.0)
    assert skips.get("SIM_SKIPPED_INCOMPLETE_REFERENCE", 0) >= 1
    assert not any(o.fixture_id == 2004 and o.market_id == 5 for o in opps)


def test_edge_and_min_acceptable_formulas() -> None:
    fair_prob = 0.50
    offered = 2.20
    edge = fair_prob * offered - 1.0
    min_acceptable = (1.0 + 0.04) / fair_prob
    assert abs(edge - 0.10) < 1e-9
    assert abs(min_acceptable - 2.08) < 1e-9


def test_no_self_comparison_reference_vs_executable(seeded_db: Path) -> None:
    opps, _ = replay.detect(str(seeded_db), None, None, 0.04, 1.4, 8.0)
    # The reference is api_football/Pinnacle (bid=4) — no opportunity should have exec=4
    assert all(
        not (o.executable_source == "api_football" and o.executable_bookmaker_id == 4)
        for o in opps
    )


def test_settle_m1_correct() -> None:
    # home win 2-1
    assert replay._settle_m1("home", 2, 1) == 1
    assert replay._settle_m1("draw", 2, 1) == 0
    assert replay._settle_m1("away", 2, 1) == 0
    # draw 1-1
    assert replay._settle_m1("draw", 1, 1) == 1
    assert replay._settle_m1("home", 1, 1) == 0
    # away win 0-2
    assert replay._settle_m1("away", 0, 2) == 1
    # no result
    assert replay._settle_m1("home", None, 1) is None


def test_settle_m5_correct() -> None:
    assert replay._settle_m5("over", 2.5, 2, 1) == 1  # total 3
    assert replay._settle_m5("under", 2.5, 2, 1) == 0
    assert replay._settle_m5("under", 2.5, 1, 1) == 1  # total 2
    assert replay._settle_m5("over", 2.5, 1, 1) == 0
    # whole line push
    assert replay._settle_m5("over", 2.0, 1, 1) is None
    assert replay._settle_m5("over", 2.5, None, 1) is None


def test_roi_unit_flat_1u() -> None:
    assert replay._roi_unit(1, 2.10) == pytest.approx(1.10)
    assert replay._roi_unit(0, 2.10) == -1.0
    assert replay._roi_unit(None, 2.10) is None


def test_edge_bucket_assignment() -> None:
    assert replay._edge_bucket(0.04) == "04_06"
    assert replay._edge_bucket(0.059) == "04_06"
    assert replay._edge_bucket(0.06) == "06_10"
    assert replay._edge_bucket(0.10) == "10_20"
    assert replay._edge_bucket(0.20) == "20_plus"
    assert replay._edge_bucket(0.99) == "20_plus"


def test_odds_bucket_assignment() -> None:
    assert replay._odds_bucket(1.50) == "1.40_1.80"
    assert replay._odds_bucket(1.80) == "1.80_2.50"
    assert replay._odds_bucket(2.50) == "2.50_4.00"
    assert replay._odds_bucket(4.00) == "4.00_8.00"
    assert replay._odds_bucket(7.99) == "4.00_8.00"


def test_max_drawdown_calculation() -> None:
    # +1, +1, -1, -1, -1, +1 → cum 1,2,1,0,-1,0 → peak 2, max dd at cum=-1 → 3.0
    pnl = [1.0, 1.0, -1.0, -1.0, -1.0, 1.0]
    assert replay._max_drawdown(pnl) == pytest.approx(3.0)
    assert replay._max_drawdown([]) == 0.0
    assert replay._max_drawdown([1.0, 2.0, 3.0]) == 0.0


def test_longest_losing_streak() -> None:
    assert replay._longest_losing_streak([1, 0, 0, 1, 0, 0, 0, 1]) == 3
    assert replay._longest_losing_streak([1, 1, 1]) == 0
    assert replay._longest_losing_streak([]) == 0


def test_candidate_segment_classification() -> None:
    promising = {
        "key": "x",
        "opportunities_n": 60,
        "settled_n": 60,
        "wins_n": 35,
        "win_rate": 0.58,
        "roi_flat_1u": 0.08,
        "total_pnl_flat_1u": 4.8,
        "avg_edge": 0.07,
        "median_edge": 0.07,
        "avg_offered_odds": 2.0,
        "avg_fair_odds": 1.9,
        "clv_available_n": 0,
        "clv_available_rate": 0,
        "avg_clv": None,
        "beat_close_rate": None,
        "max_drawdown_unit": 1.0,
        "longest_losing_streak": 3,
        "no_result_n": 0,
    }
    weak = {**promising, "key": "w", "settled_n": 25, "roi_flat_1u": 0.03}
    no_signal = {**promising, "key": "n", "settled_n": 10, "roi_flat_1u": -0.05}
    segs = replay._candidate_segments([promising, weak, no_signal], [], [], [], 0.04)
    tags = {s["key"]: s["segment_tag"] for s in segs if s["scope"] == "bookmaker"}
    assert tags == {
        "x": "PROMISING_SHADOW_SEGMENT",
        "w": "WEAK_SEGMENT",
        "n": "NO_SIGNAL",
    }


def test_candidate_segment_negative_clv_demotes() -> None:
    row = {
        "key": "neg_clv",
        "opportunities_n": 100,
        "settled_n": 100,
        "wins_n": 55,
        "win_rate": 0.55,
        "roi_flat_1u": 0.05,
        "total_pnl_flat_1u": 5.0,
        "avg_edge": 0.06,
        "median_edge": 0.06,
        "avg_offered_odds": 2.0,
        "avg_fair_odds": 1.95,
        "clv_available_n": 80,
        "clv_available_rate": 0.8,
        "avg_clv": -0.02,
        "beat_close_rate": 0.4,
        "max_drawdown_unit": 2.0,
        "longest_losing_streak": 4,
        "no_result_n": 0,
    }
    segs = replay._candidate_segments([row], [], [], [], 0.04)
    assert segs[0]["segment_tag"] == "WEAK_SEGMENT"


def test_full_run_writes_artifacts_and_decision(
    seeded_db: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(ROOT)
    out_dir = ROOT / "docs/audit_artifacts"
    result = replay.run(str(seeded_db), out_dir, None, None, 0.04, 1.4, 8.0)
    jpath = Path(result["json"])
    mpath = Path(result["md"])
    try:
        assert jpath.exists() and mpath.exists()
        payload = json.loads(jpath.read_text())
        # Limitations must include realtime/api inactive
        joined = " ".join(payload["limitations"]).lower()
        assert "real-time" in joined or "realtime" in joined or "real time" in joined
        assert "api-football" in joined
        # No opportunity comparing Pinnacle vs Pinnacle
        for o in payload["opportunities_sample"]:
            assert not (
                o["executable_source"] == "api_football"
                and o["executable_bookmaker_id"] == 4
            )
        assert payload["decision"]["decision"] in {
            "OFFLINE_REPLAY_PROMISING",
            "OFFLINE_REPLAY_WEAK",
            "OFFLINE_REPLAY_NO_SIGNAL",
            "NEEDS_REALTIME_ODDS",
        }
    finally:
        if jpath.exists():
            jpath.unlink()
        if mpath.exists():
            mpath.unlink()
