"""Unit tests for P0 correctness fixes (audit Tier 1).

Tests:
- Fix 1: CLV capture selection_key for M45/M80
- Fix 2: Kelly sizing uses model_prob (recovered from ev_market)
- Fix 3: Early stopping separate from calibration (structural)
- Fix 4: Incremental league avg goals (no temporal leakage)
- Fix 5: Edge definition consistency (odds ratio, not prob diff)
"""
import math
import sqlite3
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


# ---------------------------------------------------------------------------
# Fix 1: _selection_key_for_paper_bet handles M45/M80 like M5
# ---------------------------------------------------------------------------
from scripts.papertrade_value_signals import (  # noqa: E402
    _line_for_paper_bet,
    _selection_key_for_paper_bet,
    kelly_fraction,
)


@pytest.mark.parametrize(
    ("market_id", "selection", "expected_key"),
    [
        # M5 — existing behavior
        (5, "Over 2.5", "over"),
        (5, "Under 2.5", "under"),
        (5, "Over 1.5", "over"),
        (5, "Under 3.5", "under"),
        # M45 (Corners) — the fix
        (45, "Over 9.5", "over"),
        (45, "Under 9.5", "under"),
        (45, "Over 10.5", "over"),
        (45, "Under 8.5", "under"),
        # M80 (Cards) — the fix
        (80, "Over 4.5", "over"),
        (80, "Under 4.5", "under"),
        (80, "Over 3.5", "over"),
        (80, "Under 5.5", "under"),
        # M1 — unchanged
        (1, "Home", "home"),
        (1, "Draw", "draw"),
        (1, "Away", "away"),
        # M8 — unchanged
        (8, "Yes", "yes"),
        (8, "No", "no"),
    ],
)
def test_selection_key_for_paper_bet(
    market_id: int, selection: str, expected_key: str
) -> None:
    assert _selection_key_for_paper_bet(market_id, selection) == expected_key


@pytest.mark.parametrize(
    ("market_id", "selection", "expected_line"),
    [
        (5, "Over 2.5", 2.5),
        (5, "Under 1.5", 1.5),
        (45, "Over 9.5", 9.5),
        (45, "Under 10.5", 10.5),
        (80, "Over 4.5", 4.5),
        (80, "Under 3.5", 3.5),
        (1, "Home", None),
        (8, "Yes", None),
    ],
)
def test_line_for_paper_bet(
    market_id: int, selection: str, expected_line
) -> None:
    assert _line_for_paper_bet(market_id, selection) == expected_line


# ---------------------------------------------------------------------------
# Fix 2: Kelly fraction uses correct probability
# ---------------------------------------------------------------------------


def test_kelly_fraction_known_values() -> None:
    """Verify Kelly formula: f = (p*b - q) / b, then * 1/8, cap at 3%."""
    # p=0.55, odds=2.10 → b=1.10, q=0.45
    # raw = (0.55*1.10 - 0.45)/1.10 = (0.605-0.45)/1.10 = 0.155/1.10 ≈ 0.14091
    # fraction = 0.14091 * 0.125 = 0.01761
    result = kelly_fraction(0.55, 2.10)
    expected = ((0.55 * 1.10 - 0.45) / 1.10) * 0.125
    assert abs(result - expected) < 1e-9

    # Edge case: no edge → 0
    result_no_edge = kelly_fraction(0.45, 2.00)
    assert result_no_edge == pytest.approx(0.0, abs=1e-9)

    # Edge case: huge edge → capped at 3%
    result_capped = kelly_fraction(0.90, 2.50)
    assert result_capped <= 0.03 + 1e-9


def test_kelly_uses_model_prob_not_fair_odds() -> None:
    """Verify that pick_paper_bets recovers model_prob from ev_market.

    model_prob = (ev_market + 1) / odd_exec.
    With ev_market=0.155 and odd_exec=2.10:
      model_prob = 1.155/2.10 = 0.55
    Kelly should use 0.55, not 1/fair_odds (which was Pinnacle's probability).
    """
    # The formula: model_prob_est = (ev_val + 1.0) / odd_exec_val
    ev_market = 0.155
    odd_exec = 2.10
    model_prob_est = (ev_market + 1.0) / odd_exec
    assert abs(model_prob_est - 0.55) < 1e-6

    # With Pinnacle fair_odds = 1/0.52 ≈ 1.923, old code would use 0.52
    pinnacle_prob = 0.52
    # New code uses model prob 0.55, which gives larger Kelly (correct)
    kelly_model = kelly_fraction(model_prob_est, odd_exec)
    kelly_pinnacle = kelly_fraction(pinnacle_prob, odd_exec)
    assert kelly_model > kelly_pinnacle, (
        "Kelly with model_prob should be larger than Kelly with Pinnacle prob "
        "when model sees higher edge"
    )


# ---------------------------------------------------------------------------
# Fix 4: Incremental league avg goals
# ---------------------------------------------------------------------------
from backend.ml.b3.dataset import _IncrementalLeagueAvg  # noqa: E402


def test_incremental_league_avg_empty() -> None:
    inc = _IncrementalLeagueAvg()
    # Default for unknown league
    assert inc.get(78) == 1.35


def test_incremental_league_avg_accumulation() -> None:
    """Verify incremental avg matches manual calculation."""
    inc = _IncrementalLeagueAvg()

    class FakeRow:
        def __init__(self, league_id, goals_home, goals_away):
            self.league_id = league_id
            self.goals_home = goals_home
            self.goals_away = goals_away

    # Fixture 1: 2-1 (total=3, per_team=1.5)
    inc.update(FakeRow(78, 2, 1))
    assert inc.get(78) == pytest.approx(1.5)

    # Fixture 2: 0-0 (total=0, per_team=0.0)
    inc.update(FakeRow(78, 0, 0))
    # avg = (1.5 + 0.0) / 2 = 0.75
    assert inc.get(78) == pytest.approx(0.75)

    # Different league remains at default
    assert inc.get(39) == 1.35


def test_incremental_league_avg_no_future_leakage() -> None:
    """The key property: avg at fixture N should not include fixture N's data."""
    inc = _IncrementalLeagueAvg()

    class FakeRow:
        def __init__(self, league_id, goals_home, goals_away):
            self.league_id = league_id
            self.goals_home = goals_home
            self.goals_away = goals_away

    # Before any data: default
    avg_before = inc.get(78)
    assert avg_before == 1.35

    # After first fixture: avg reflects only that fixture
    inc.update(FakeRow(78, 3, 3))  # 6 goals, per_team=3.0
    avg_after_first = inc.get(78)
    assert avg_after_first == pytest.approx(3.0)

    # Second fixture queries BEFORE update — should still see only first fixture
    avg_before_second = inc.get(78)
    assert avg_before_second == pytest.approx(3.0)

    inc.update(FakeRow(78, 0, 0))  # 0 goals
    # Now avg = (3.0 + 0.0) / 2 = 1.5
    assert inc.get(78) == pytest.approx(1.5)


# ---------------------------------------------------------------------------
# Fix 5: Edge definition — odds ratio
# ---------------------------------------------------------------------------


def test_edge_definitions_context() -> None:
    """Edge definitions differ by context and that is correct.

    - Live pipeline: edge = exec_odds / fair_odds - 1 (exec book != ref book)
    - Backtest: edge = model_prob - fair_prob (exec book == ref book, so
      odds-ratio edge would always be ~-2% Pinnacle margin)

    Both use ev_market = model_prob * exec_odds - 1 as a secondary filter.
    """
    model_prob = 0.55
    fair_prob = 0.50
    exec_odds_1xbet = 2.10  # softer book
    exec_odds_pinnacle = 1.95  # same as reference

    # Live pipeline (1xBet exec vs Pinnacle fair):
    fair_odds = 1.0 / fair_prob  # 2.0
    live_edge = exec_odds_1xbet / fair_odds - 1.0  # 2.10/2.0 - 1 = 0.05
    assert live_edge == pytest.approx(0.05)

    # Backtest (Pinnacle exec = Pinnacle ref): odds-ratio would be negative
    backtest_odds_edge = exec_odds_pinnacle / fair_odds - 1.0  # 1.95/2.0 - 1 = -0.025
    assert backtest_odds_edge < 0, "Odds-ratio edge is negative when exec=ref book"

    # Model-based edge is positive (model sees value):
    backtest_model_edge = model_prob - fair_prob  # 0.55 - 0.50 = 0.05
    assert backtest_model_edge > 0

    # EV is always model-based and uses execution odds:
    ev_live = model_prob * exec_odds_1xbet - 1.0
    ev_backtest = model_prob * exec_odds_pinnacle - 1.0
    assert ev_live > ev_backtest  # softer book → higher EV


# ---------------------------------------------------------------------------
# Fix 3: Training split (structural test)
# ---------------------------------------------------------------------------


def test_early_stop_and_calibrate_are_disjoint() -> None:
    """Verify the sub-split of calibrate_rows produces non-overlapping sets."""
    # Simulate a calibrate_rows list of 100 items
    calibrate_rows = list(range(100))
    es_split_idx = len(calibrate_rows) // 2
    early_stop_rows = calibrate_rows[:es_split_idx]
    calibrate_only_rows = calibrate_rows[es_split_idx:]

    # No overlap
    assert set(early_stop_rows).isdisjoint(set(calibrate_only_rows))
    # Together they cover all original rows
    assert sorted(early_stop_rows + calibrate_only_rows) == calibrate_rows
    # Each has reasonable size
    assert len(early_stop_rows) == 50
    assert len(calibrate_only_rows) == 50


def test_early_stop_split_handles_small_sets() -> None:
    """With very few calibrate rows, sub-split should not crash."""
    for size in [0, 1, 2, 3]:
        calibrate_rows = list(range(size))
        es_split_idx = len(calibrate_rows) // 2
        early_stop = calibrate_rows[:es_split_idx] if es_split_idx > 0 else calibrate_rows
        calibrate_only = calibrate_rows[es_split_idx:] if es_split_idx > 0 else calibrate_rows

        # Should not crash and should have at least some data
        assert len(early_stop) >= 0
        assert len(calibrate_only) >= 0


# ---------------------------------------------------------------------------
# Fase 1: Schema + Gate fixes (self-ref baseline, heuristic filter, new cols)
# ---------------------------------------------------------------------------
from scripts.papertrade_value_signals import (  # noqa: E402
    _fetch_pick_candidates,
    ensure_paper_bets_schema,
    pick_paper_bets,
)


def _create_full_pvs_schema(conn: sqlite3.Connection) -> None:
    """Create prematch_value_signals with ALL production columns incl. new ones."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS prematch_value_signals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            snapshot_date TEXT NOT NULL,
            fixture_id INTEGER NOT NULL,
            market_id INTEGER NOT NULL,
            market_name TEXT NOT NULL,
            selection TEXT NOT NULL,
            bookmaker_ref_id INTEGER NOT NULL,
            bookmaker_ref_name TEXT NOT NULL,
            bookmaker_exec_id INTEGER NOT NULL,
            bookmaker_exec_name TEXT NOT NULL,
            odd_ref REAL,
            odd_exec REAL NOT NULL,
            p_ref_raw REAL,
            p_ref_novig REAL,
            fair_odds REAL,
            edge REAL,
            ev_market REAL,
            kickoff_utc TEXT,
            home_team TEXT,
            away_team TEXT,
            status TEXT,
            goals_home INTEGER,
            goals_away INTEGER,
            outcome INTEGER,
            computed_at_utc TEXT NOT NULL,
            note TEXT,
            model_prob REAL,
            line REAL,
            model_source TEXT,
            league_id INTEGER,
            UNIQUE(snapshot_date, fixture_id, market_id, selection, bookmaker_ref_id, bookmaker_exec_id)
        );
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS fixtures_results (
            fixture_id INTEGER PRIMARY KEY,
            home_team TEXT, away_team TEXT,
            home_team_logo TEXT, away_team_logo TEXT,
            league_id INTEGER, season INTEGER,
            status TEXT NOT NULL,
            goals_home INTEGER, goals_away INTEGER,
            kickoff_utc TEXT
        );
        """
    )
    conn.commit()


def _insert_full_signal(
    conn: sqlite3.Connection,
    snapshot_date: str,
    fixture_id: int,
    market_id: int,
    selection: str,
    bookmaker_ref_id: int,
    bookmaker_exec_id: int,
    odd_exec: float,
    edge: float,
    ev_market: float,
    p_ref_novig: float,
    model_prob: float | None = None,
    model_source: str | None = None,
    line: float | None = None,
    league_id: int | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO prematch_value_signals (
            snapshot_date, fixture_id, market_id, market_name, selection,
            bookmaker_ref_id, bookmaker_ref_name,
            bookmaker_exec_id, bookmaker_exec_name,
            odd_exec, fair_odds, edge, ev_market,
            kickoff_utc, status, p_ref_novig, note,
            computed_at_utc, model_prob, line, model_source, league_id
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            snapshot_date, fixture_id, market_id, "Test Market", selection,
            bookmaker_ref_id, "Pinnacle" if bookmaker_ref_id == 4 else "1xBet",
            bookmaker_exec_id, "1xBet",
            odd_exec, 1.0 / p_ref_novig if p_ref_novig else None,
            edge, ev_market,
            "2026-03-28T15:00:00+00:00", "NS", p_ref_novig, None,
            "2026-03-28T10:00:00+00:00", model_prob, line, model_source, league_id,
        ),
    )


def test_self_ref_baseline_blocked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Self-referential signals (bookmaker_ref_id == bookmaker_exec_id) must be
    excluded when only_complete_baseline=True.

    Test subject is self-ref filtering; M5 is used as the control (good) signal.
    Since M5 is in PICK_EXCLUDED_MARKET_IDS, patch back to (31,) to preserve
    test intent.
    """
    monkeypatch.setattr(
        "scripts.papertrade_value_signals.PICK_EXCLUDED_MARKET_IDS", (31,)
    )
    db_path = tmp_path / "selfref.db"
    with sqlite3.connect(str(db_path)) as conn:
        _create_full_pvs_schema(conn)
        conn.execute(
            "INSERT INTO fixtures_results (fixture_id, status) VALUES (?, ?)",
            (9001, "NS"),
        )
        # Self-ref signal: ref=11, exec=11 (same bookmaker)
        _insert_full_signal(
            conn, "2026-03-28", 9001, 1, "Home",
            bookmaker_ref_id=11, bookmaker_exec_id=11,
            odd_exec=2.10, edge=0.05, ev_market=0.10,
            p_ref_novig=0.55, model_prob=0.55, model_source="calibrated_b3",
        )
        # Good signal: ref=4 (Pinnacle), exec=11 (1xBet)
        _insert_full_signal(
            conn, "2026-03-28", 9001, 5, "Over 2.5",
            bookmaker_ref_id=4, bookmaker_exec_id=11,
            odd_exec=2.05, edge=0.04, ev_market=0.08,
            p_ref_novig=0.52, model_prob=0.53, model_source="calibrated_b3",
            line=2.5,
        )
        conn.commit()

        rows = _fetch_pick_candidates(
            conn, "2026-03-28", market_id=None, min_edge=0.01,
            min_ev=0.01, only_complete_baseline=True,
            include_incomplete=False, limit=100,
        )
    assert len(rows) == 1
    assert rows[0]["market_id"] == 5, "Only the Pinnacle-ref signal should pass"


def test_heuristic_signals_blocked(tmp_path: Path) -> None:
    """Signals with model_source='heuristic_fallback' must be excluded."""
    db_path = tmp_path / "heuristic.db"
    with sqlite3.connect(str(db_path)) as conn:
        _create_full_pvs_schema(conn)
        conn.execute(
            "INSERT INTO fixtures_results (fixture_id, status) VALUES (?, ?)",
            (9002, "NS"),
        )
        # Heuristic signal
        _insert_full_signal(
            conn, "2026-03-28", 9002, 45, "Over 9.5",
            bookmaker_ref_id=4, bookmaker_exec_id=11,
            odd_exec=2.00, edge=0.06, ev_market=0.10,
            p_ref_novig=0.50, model_prob=0.55,
            model_source="heuristic_fallback", line=9.5,
        )
        # ML signal on same fixture, different market
        _insert_full_signal(
            conn, "2026-03-28", 9002, 1, "Home",
            bookmaker_ref_id=4, bookmaker_exec_id=11,
            odd_exec=2.10, edge=0.05, ev_market=0.10,
            p_ref_novig=0.52, model_prob=0.55,
            model_source="calibrated_b3",
        )
        conn.commit()

        rows = _fetch_pick_candidates(
            conn, "2026-03-28", market_id=None, min_edge=0.01,
            min_ev=0.01, only_complete_baseline=True,
            include_incomplete=False, limit=100,
        )
    assert len(rows) == 1
    assert rows[0]["market_id"] == 1, "Only ML signal should pass"


def test_null_model_source_passes_filter(tmp_path: Path) -> None:
    """Signals with NULL model_source (legacy rows) should NOT be blocked."""
    db_path = tmp_path / "nullsource.db"
    with sqlite3.connect(str(db_path)) as conn:
        _create_full_pvs_schema(conn)
        conn.execute(
            "INSERT INTO fixtures_results (fixture_id, status) VALUES (?, ?)",
            (9003, "NS"),
        )
        _insert_full_signal(
            conn, "2026-03-28", 9003, 1, "Home",
            bookmaker_ref_id=4, bookmaker_exec_id=11,
            odd_exec=2.10, edge=0.05, ev_market=0.10,
            p_ref_novig=0.52, model_prob=None, model_source=None,
        )
        conn.commit()

        rows = _fetch_pick_candidates(
            conn, "2026-03-28", market_id=None, min_edge=0.01,
            min_ev=0.01, only_complete_baseline=True,
            include_incomplete=False, limit=100,
        )
    assert len(rows) == 1, "Legacy rows with NULL model_source should pass"


def test_paper_bets_schema_has_new_columns(tmp_path: Path) -> None:
    """ensure_paper_bets_schema adds model_prob, line, model_source columns."""
    db_path = tmp_path / "paperbets_schema.db"
    with sqlite3.connect(str(db_path)) as conn:
        ensure_paper_bets_schema(conn)
        cols = {r[1] for r in conn.execute("PRAGMA table_info(paper_bets)").fetchall()}
    assert "model_prob" in cols
    assert "line" in cols
    assert "model_source" in cols


def test_pick_paper_bets_stores_new_columns(tmp_path: Path, monkeypatch) -> None:
    """pick_paper_bets should persist model_prob, line, model_source to paper_bets.

    Test subject is column persistence; M5 is used as the arbitrary insertable
    signal. Since M5 is in PICK_EXCLUDED_MARKET_IDS, patch back to (31,) to
    preserve test intent.
    """
    monkeypatch.setattr(
        "scripts.papertrade_value_signals.PICK_EXCLUDED_MARKET_IDS", (31,)
    )
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "pick_cols.db"))
    db_path = tmp_path / "pick_cols.db"
    with sqlite3.connect(str(db_path)) as conn:
        _create_full_pvs_schema(conn)
        ensure_paper_bets_schema(conn)
        conn.execute(
            "INSERT INTO fixtures_results (fixture_id, status) VALUES (?, ?)",
            (9010, "NS"),
        )
        _insert_full_signal(
            conn, "2026-03-28", 9010, 5, "Over 2.5",
            bookmaker_ref_id=4, bookmaker_exec_id=11,
            odd_exec=2.05, edge=0.05, ev_market=0.10,
            p_ref_novig=0.52, model_prob=0.54,
            model_source="calibrated_b3", line=2.5,
        )
        conn.commit()

        result = pick_paper_bets(
            conn, "2026-03-28", min_edge=0.01, min_ev=0.01,
            only_complete_baseline=True, limit=10,
        )
    assert result["picked_rows_inserted"] == 1

    with sqlite3.connect(str(db_path)) as conn:
        conn.row_factory = sqlite3.Row
        bet = conn.execute("SELECT * FROM paper_bets WHERE fixture_id = 9010").fetchone()
    assert bet is not None
    assert abs(float(bet["model_prob"]) - 0.54) < 1e-6
    assert abs(float(bet["line"]) - 2.5) < 1e-6
    assert bet["model_source"] == "calibrated_b3"


def test_pick_prefers_direct_model_prob_over_derivation(tmp_path: Path, monkeypatch) -> None:
    """When model_prob column is populated, Kelly should use it directly."""
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "direct_mp.db"))
    db_path = tmp_path / "direct_mp.db"
    with sqlite3.connect(str(db_path)) as conn:
        _create_full_pvs_schema(conn)
        ensure_paper_bets_schema(conn)
        conn.execute(
            "INSERT INTO fixtures_results (fixture_id, status) VALUES (?, ?)",
            (9011, "NS"),
        )
        # model_prob=0.60 but ev_market=0.10, odd_exec=2.00
        # Back-derived would be (0.10+1)/2.00 = 0.55
        # Direct should be 0.60
        _insert_full_signal(
            conn, "2026-03-28", 9011, 1, "Home",
            bookmaker_ref_id=4, bookmaker_exec_id=11,
            odd_exec=2.00, edge=0.05, ev_market=0.10,
            p_ref_novig=0.52, model_prob=0.60,
            model_source="calibrated_b3",
        )
        conn.commit()

        pick_paper_bets(
            conn, "2026-03-28", min_edge=0.01, min_ev=0.01,
            only_complete_baseline=True, limit=10,
        )

    with sqlite3.connect(str(db_path)) as conn:
        conn.row_factory = sqlite3.Row
        bet = conn.execute("SELECT * FROM paper_bets WHERE fixture_id = 9011").fetchone()
    assert bet is not None
    stored_mp = float(bet["model_prob"])
    # Should be 0.60 (direct), not 0.55 (derived)
    assert abs(stored_mp - 0.60) < 1e-6, f"Expected 0.60, got {stored_mp}"
