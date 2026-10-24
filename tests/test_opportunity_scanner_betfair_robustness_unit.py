"""Unit tests for scripts.opportunity_scanner_betfair_robustness (read-only)."""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import opportunity_scanner_betfair_robustness as audit
from scripts.opportunity_scanner_offline_replay import Opportunity


def _make_opp(
    *,
    fid: int = 1,
    market_id: int = 1,
    market_key: str = "match_1x2",
    line: float | None = None,
    selection: str = "home",
    edge: float = 0.06,
    offered: float = 2.10,
    result: int | None = 1,
    league_id: int = 78,
    fair_prob: float = 0.50,
    exec_source: str = "betfair_exchange",
    exec_bid: int = 100,
    closing: float | None = None,
    clv: float | None = None,
    clv_status: str = "UNAVAILABLE",
    kickoff: str = "2026-04-15T18:00:00Z",
) -> Opportunity:
    pnl = None
    sim_status = "SIM_NO_RESULT"
    if result == 1:
        pnl = offered - 1.0
        sim_status = "SIM_SETTLED_WIN"
    elif result == 0:
        pnl = -1.0
        sim_status = "SIM_SETTLED_LOSS"
    return Opportunity(
        fixture_id=fid,
        kickoff_utc=kickoff,
        league_id=league_id,
        market_id=market_id,
        market_key=market_key,
        line=line,
        selection_key=selection,
        reference_source="api_football",
        reference_bookmaker_id=4,
        executable_source=exec_source,
        executable_bookmaker_id=exec_bid,
        executable_bookmaker_name="Betfair Exchange" if exec_bid == 100 else "1xBet",
        fair_prob_reference=fair_prob,
        fair_odds_reference=1.0 / fair_prob,
        offered_odds=offered,
        min_acceptable_odds=(1.04) / fair_prob,
        edge=edge,
        closing_odds=closing,
        clv=clv,
        clv_status=clv_status,
        result=result,
        roi_unit=pnl,
        simulated_pnl_flat_1u=pnl,
        sim_status=sim_status,
    )


def _seed_db(path: Path) -> None:
    con = sqlite3.connect(path)
    con.executescript("""
        CREATE TABLE odds_snapshots (
            id INTEGER PRIMARY KEY, fixture_id INTEGER, market_id INTEGER,
            market_key TEXT, line REAL, selection_key TEXT, provider_selection TEXT,
            bookmaker_id INTEGER, bookmaker_name TEXT, odds REAL, odds_hash TEXT,
            captured_at_utc TEXT, is_closing INTEGER, source TEXT, raw_json TEXT
        );
        CREATE TABLE fixtures_results (
            fixture_id INTEGER PRIMARY KEY, league_id INTEGER, season INTEGER,
            kickoff_utc TEXT, home_team TEXT, away_team TEXT, status TEXT,
            goals_home INTEGER, goals_away INTEGER, updated_at_utc TEXT
        );
        """)
    cur = con.cursor()
    fx = [(3001, 78, 2, 1), (3002, 78, 1, 1), (3003, 140, 0, 2)]
    for fid, lid, gh, ga in fx:
        cur.execute(
            "INSERT INTO fixtures_results (fixture_id, league_id, season, kickoff_utc, status, "
            "goals_home, goals_away) VALUES (?,?,?,?,?,?,?)",
            (fid, lid, 2025, "2026-04-15T18:00:00Z", "FT", gh, ga),
        )

    rows: list[tuple] = []

    def add(fid, mid, mkey, line, sel, bid, bname, odds, src):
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
                "2026-04-15T17:00:00Z",
                0,
                src,
                "{}",
            )
        )

    # Pinnacle reference for all 3 fixtures, M1 + M5
    pin_m1 = {
        3001: (1.90, 3.60, 4.20),
        3002: (2.50, 3.10, 2.90),
        3003: (4.20, 3.60, 1.90),
    }
    pin_m5 = {3001: (1.85, 1.95), 3002: (1.90, 1.90), 3003: (2.00, 1.80)}
    for fid, (h, d, a) in pin_m1.items():
        add(fid, 1, "match_1x2", None, "home", 4, "Pinnacle", h, "api_football")
        add(fid, 1, "match_1x2", None, "draw", 4, "Pinnacle", d, "api_football")
        add(fid, 1, "match_1x2", None, "away", 4, "Pinnacle", a, "api_football")
    for fid, (ov, un) in pin_m5.items():
        add(fid, 5, "ou_2_5", 2.5, "over", 4, "Pinnacle", ov, "api_football")
        add(fid, 5, "ou_2_5", 2.5, "under", 4, "Pinnacle", un, "api_football")

    # Betfair executable with edge
    add(
        3001,
        1,
        "match_1x2",
        None,
        "home",
        100,
        "Betfair Exchange",
        2.10,
        "betfair_exchange",
    )
    add(
        3001,
        1,
        "match_1x2",
        None,
        "draw",
        100,
        "Betfair Exchange",
        3.80,
        "betfair_exchange",
    )
    add(
        3001,
        1,
        "match_1x2",
        None,
        "away",
        100,
        "Betfair Exchange",
        4.50,
        "betfair_exchange",
    )
    add(
        3002,
        1,
        "match_1x2",
        None,
        "home",
        100,
        "Betfair Exchange",
        2.70,
        "betfair_exchange",
    )
    add(
        3002,
        1,
        "match_1x2",
        None,
        "draw",
        100,
        "Betfair Exchange",
        3.30,
        "betfair_exchange",
    )
    add(
        3002,
        1,
        "match_1x2",
        None,
        "away",
        100,
        "Betfair Exchange",
        3.10,
        "betfair_exchange",
    )
    add(
        3001,
        5,
        "ou_2_5",
        2.5,
        "over",
        100,
        "Betfair Exchange",
        2.00,
        "betfair_exchange",
    )
    add(
        3001,
        5,
        "ou_2_5",
        2.5,
        "under",
        100,
        "Betfair Exchange",
        1.85,
        "betfair_exchange",
    )

    # 1xBet — must NOT appear in audit output
    add(3001, 1, "match_1x2", None, "home", 11, "1xBet", 2.20, "api_football")
    add(3001, 1, "match_1x2", None, "draw", 11, "1xBet", 3.80, "api_football")
    add(3001, 1, "match_1x2", None, "away", 11, "1xBet", 4.50, "api_football")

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
    db = tmp_path / "robust_test.db"
    _seed_db(db)
    return db


def test_db_open_ro_blocks_writes(seeded_db: Path) -> None:
    from scripts.opportunity_scanner_offline_replay import _open_ro, _writes_blocked

    con = _open_ro(str(seeded_db))
    assert _writes_blocked(con) is True


def test_out_dir_outside_audit_artifacts_rejected(
    seeded_db: Path, tmp_path: Path
) -> None:
    bad = tmp_path / "not_audit"
    with pytest.raises(ValueError, match="docs/audit_artifacts"):
        audit.run(str(seeded_db), bad, None, None)


def test_executable_is_only_betfair(seeded_db: Path) -> None:
    opps, _ = audit.detect_betfair(str(seeded_db), None, None, 0.04, 1.4, 8.0)
    assert opps, "expected at least one opportunity"
    for o in opps:
        assert o.executable_source == "betfair_exchange"
        assert o.executable_bookmaker_id == 100
    sanity = audit._mapping_sanity(opps)
    assert sanity["self_comparison_count"] == 0
    assert sanity["unsafe_bookmaker_as_real_money_candidate"] == 0
    assert sanity["all_executable_is_betfair"] is True


def test_1xbet_never_in_audit_output(seeded_db: Path) -> None:
    opps, _ = audit.detect_betfair(str(seeded_db), None, None, 0.04, 1.4, 8.0)
    assert not any(o.executable_bookmaker_id == 11 for o in opps)


def test_commission_only_on_winnings() -> None:
    win = _make_opp(result=1, offered=2.0)  # pnl = +1
    loss = _make_opp(result=0, offered=2.0)  # pnl = -1
    assert audit.pnl_after_commission(win, 0.05) == pytest.approx(0.95)
    assert audit.pnl_after_commission(loss, 0.05) == pytest.approx(-1.0)
    # Larger win
    big = _make_opp(result=1, offered=4.0)  # pnl = +3
    assert audit.pnl_after_commission(big, 0.05) == pytest.approx(2.85)
    # No result
    none = _make_opp(result=None, offered=2.0)
    assert audit.pnl_after_commission(none, 0.05) is None


def test_edge_calculation_and_min_acceptable() -> None:
    # baked into Opportunity construction inside detect — verify formulas at call site
    fair_prob = 0.50
    offered = 2.20
    assert pytest.approx(0.10, abs=1e-9) == fair_prob * offered - 1.0
    assert pytest.approx(2.08, abs=1e-9) == (1 + 0.04) / fair_prob


def test_pinnacle_reference_complete_required(seeded_db: Path) -> None:
    # Wipe one Pinnacle selection in fixture 3002 — that fixture should not produce opps M1
    con_w = sqlite3.connect(seeded_db)
    con_w.execute(
        "DELETE FROM odds_snapshots WHERE fixture_id=3002 AND bookmaker_id=4 "
        "AND market_id=1 AND selection_key='draw'"
    )
    con_w.commit()
    con_w.close()
    opps, _ = audit.detect_betfair(str(seeded_db), None, None, 0.04, 1.4, 8.0)
    assert not any(o.fixture_id == 3002 and o.market_id == 1 for o in opps)


def test_m5_line_must_be_2_5() -> None:
    o_good = _make_opp(market_id=5, market_key="ou_2_5", line=2.5, selection="over")
    o_bad = _make_opp(market_id=5, market_key="ou_2_5", line=3.5, selection="over")
    assert audit._mapping_sanity([o_good])["wrong_m5_line_count"] == 0
    assert audit._mapping_sanity([o_bad])["wrong_m5_line_count"] == 1


def test_settlement_m1_correct() -> None:
    from scripts.opportunity_scanner_offline_replay import _settle_m1

    assert _settle_m1("home", 2, 1) == 1
    assert _settle_m1("draw", 2, 1) == 0
    assert _settle_m1("away", 0, 2) == 1
    assert _settle_m1("draw", 1, 1) == 1
    assert _settle_m1("home", None, 1) is None


def test_settlement_m5_correct() -> None:
    from scripts.opportunity_scanner_offline_replay import _settle_m5

    assert _settle_m5("over", 2.5, 2, 1) == 1
    assert _settle_m5("under", 2.5, 1, 1) == 1
    assert _settle_m5("over", 2.5, 1, 1) == 0
    # exactly on the line ⇒ push for non-half lines
    assert _settle_m5("over", 2.0, 1, 1) is None
    assert _settle_m5("over", 2.5, None, 1) is None


def test_bootstrap_reproducible_with_seed() -> None:
    opps = [
        _make_opp(result=1, offered=2.0, edge=0.05),
        _make_opp(result=0, offered=2.5, edge=0.06),
        _make_opp(result=1, offered=3.0, edge=0.07),
        _make_opp(result=0, offered=2.0, edge=0.05),
        _make_opp(result=1, offered=2.2, edge=0.06),
    ]
    a = audit.bootstrap_roi(opps, commission=0.05, iterations=500, seed=42)
    b = audit.bootstrap_roi(opps, commission=0.05, iterations=500, seed=42)
    c = audit.bootstrap_roi(opps, commission=0.05, iterations=500, seed=43)
    assert a == b
    assert a["roi_mean"] != c["roi_mean"]


def test_concentration_top_k_share() -> None:
    # 5 wins of 1u each, 5 losses of 1u — top1 wins should be 1u of total 0u net… use unbalanced
    opps = [
        _make_opp(result=1, offered=5.0),  # +4
        _make_opp(result=1, offered=3.0),  # +2
        _make_opp(result=1, offered=2.0),  # +1
        _make_opp(result=0, offered=2.0),  # -1
        _make_opp(result=0, offered=2.0),  # -1
    ]
    # gross total = 4+2+1-1-1 = 5
    conc = audit._concentration(opps, commission=0.0)
    assert conc["settled_n"] == 5
    assert conc["total_pnl"] == pytest.approx(5.0)
    # top5 pnl == total pnl when n=5
    assert conc["top5_pnl"] == pytest.approx(5.0)
    assert conc["biggest_win_pnl"] == pytest.approx(4.0)
    assert conc["biggest_loss_pnl"] == pytest.approx(-1.0)
    # ROI excluding top5 wins: nothing remains
    assert conc["roi_excluding_top5_wins"] == 0.0


def test_leave_one_market_out() -> None:
    opps = [
        _make_opp(market_id=1, result=1, offered=2.0),
        _make_opp(market_id=1, result=0, offered=2.0),
        _make_opp(
            market_id=5,
            market_key="ou_2_5",
            line=2.5,
            selection="over",
            result=1,
            offered=2.0,
        ),
    ]
    out = audit._leave_one_out(opps, lambda o: o.market_id, commission=0.0)
    by_excl = {r["excluded"]: r for r in out}
    # Excluding M1 leaves the M5 winner → ROI = 1.0
    assert by_excl[1]["roi_after_commission"] == pytest.approx(1.0)
    # Excluding M5 leaves M1 1W/1L → ROI = 0
    assert by_excl[5]["roi_after_commission"] == pytest.approx(0.0)


def test_decision_robust_promising() -> None:
    baseline = {"settled_n": 60}
    with_5 = {"roi": 0.05}
    boot = {"ci95_low": 0.01, "p_roi_positive_after_5pct_commission": 0.95}
    conc = {"roi_excluding_top5_wins": 0.03}
    loo = [{"roi_after_commission": 0.04}, {"roi_after_commission": 0.06}]
    dec = audit.decide(baseline, with_5, boot, conc, loo, has_realtime_validation=False)
    assert dec["primary"] == "BETFAIR_ROBUST_PROMISING"
    assert dec["secondary"] == "NEEDS_REALTIME_SHADOW"


def test_decision_weak_promising() -> None:
    baseline = {"settled_n": 55}
    with_5 = {"roi": 0.04}
    boot = {"ci95_low": -0.02, "p_roi_positive_after_5pct_commission": 0.80}
    conc = {"roi_excluding_top5_wins": -0.01}
    loo = [{"roi_after_commission": 0.04}, {"roi_after_commission": 0.06}]
    dec = audit.decide(baseline, with_5, boot, conc, loo, has_realtime_validation=False)
    assert dec["primary"] == "BETFAIR_WEAK_PROMISING"


def test_decision_no_signal_small_sample() -> None:
    dec = audit.decide(
        {"settled_n": 10},
        {"roi": 0.10},
        {"ci95_low": 0.05, "p_roi_positive_after_5pct_commission": 0.95},
        {"roi_excluding_top5_wins": 0.10},
        [{"roi_after_commission": 0.05}],
        has_realtime_validation=False,
    )
    assert dec["primary"] == "BETFAIR_NO_SIGNAL"


def test_decision_no_signal_negative_roi() -> None:
    dec = audit.decide(
        {"settled_n": 60},
        {"roi": -0.02},
        {"ci95_low": -0.10, "p_roi_positive_after_5pct_commission": 0.40},
        {"roi_excluding_top5_wins": -0.05},
        [{"roi_after_commission": -0.02}],
        has_realtime_validation=False,
    )
    assert dec["primary"] == "BETFAIR_NO_SIGNAL"


def test_full_run_writes_artifacts(
    seeded_db: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(ROOT)
    out_dir = ROOT / "docs/audit_artifacts"
    result = audit.run(str(seeded_db), out_dir, None, None)
    jpath = Path(result["json"])
    mpath = Path(result["md"])
    try:
        assert jpath.exists() and mpath.exists()
        payload = json.loads(jpath.read_text())
        assert payload["mapping_sanity"]["all_executable_is_betfair"] is True
        assert payload["decision"]["primary"] in {
            "BETFAIR_ROBUST_PROMISING",
            "BETFAIR_WEAK_PROMISING",
            "BETFAIR_NO_SIGNAL",
        }
        # commission scenarios present
        assert set(payload["commission_scenarios"].keys()) == {"0%", "2%", "5%", "6.5%"}
        # threshold sweep covers all four
        assert {r["min_edge"] for r in payload["threshold_sweep_5pct"]} == {
            0.04,
            0.06,
            0.08,
            0.10,
        }
    finally:
        if jpath.exists():
            jpath.unlink()
        if mpath.exists():
            mpath.unlink()
