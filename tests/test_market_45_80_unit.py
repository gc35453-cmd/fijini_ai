"""Tests for Markets 45 (Corners O/U) and 80 (Cards O/U) end-to-end support.

Covers: label functions, settlement logic, training integration, and value report routing.
"""
import sqlite3
import sys
import tempfile
from pathlib import Path
from typing import Optional

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.ml.b3.constants import (
    MARKET_45_ANCHOR_LINE,
    MARKET_80_ANCHOR_LINE,
)
from backend.ml.b3.dataset import _label_market_45, _label_market_80
from scripts.papertrade_value_signals import (
    _parse_ou_selection,
    _result_for_market,
    _result_for_ou,
    ensure_paper_bets_schema,
    list_pending_stats_recovery_candidates,
    settle_pending_bets,
)


# ── Anchor Line Constants ──────────────────────────────────────────

def test_anchor_line_market_45() -> None:
    assert MARKET_45_ANCHOR_LINE == 9.5


def test_anchor_line_market_80() -> None:
    assert MARKET_80_ANCHOR_LINE == 4.5


# ── Label Functions (dataset.py) ───────────────────────────────────

StatsLookup = dict


def _make_stats(corners: Optional[int] = None, yellow_cards: Optional[int] = None) -> dict:
    return {"corner_kicks": corners, "yellow_cards": yellow_cards}


class TestLabelMarket45:
    def test_over(self) -> None:
        lookup: StatsLookup = {
            (100, "home"): _make_stats(corners=6),
            (100, "away"): _make_stats(corners=5),
        }
        # 6+5=11 > 9.5
        assert _label_market_45(100, lookup, "home", "away") == "over"

    def test_under(self) -> None:
        lookup: StatsLookup = {
            (100, "home"): _make_stats(corners=4),
            (100, "away"): _make_stats(corners=4),
        }
        # 4+4=8 < 9.5
        assert _label_market_45(100, lookup, "home", "away") == "under"

    def test_exactly_on_half_line_under(self) -> None:
        lookup: StatsLookup = {
            (100, "home"): _make_stats(corners=5),
            (100, "away"): _make_stats(corners=4),
        }
        # 5+4=9 < 9.5 → under (half-line, no push)
        assert _label_market_45(100, lookup, "home", "away") == "under"

    def test_none_when_stats_lookup_is_none(self) -> None:
        assert _label_market_45(100, None, "home", "away") is None

    def test_none_when_home_stats_missing(self) -> None:
        lookup: StatsLookup = {
            (100, "away"): _make_stats(corners=5),
        }
        assert _label_market_45(100, lookup, "home", "away") is None

    def test_none_when_away_stats_missing(self) -> None:
        lookup: StatsLookup = {
            (100, "home"): _make_stats(corners=5),
        }
        assert _label_market_45(100, lookup, "home", "away") is None

    def test_none_when_corner_kicks_is_none(self) -> None:
        lookup: StatsLookup = {
            (100, "home"): _make_stats(corners=None),
            (100, "away"): _make_stats(corners=5),
        }
        assert _label_market_45(100, lookup, "home", "away") is None


class TestLabelMarket80:
    def test_over(self) -> None:
        lookup: StatsLookup = {
            (200, "home"): _make_stats(yellow_cards=3),
            (200, "away"): _make_stats(yellow_cards=2),
        }
        # 3+2=5 > 4.5
        assert _label_market_80(200, lookup, "home", "away") == "over"

    def test_under(self) -> None:
        lookup: StatsLookup = {
            (200, "home"): _make_stats(yellow_cards=2),
            (200, "away"): _make_stats(yellow_cards=2),
        }
        # 2+2=4 < 4.5
        assert _label_market_80(200, lookup, "home", "away") == "under"

    def test_none_when_stats_lookup_is_none(self) -> None:
        assert _label_market_80(200, None, "home", "away") is None

    def test_none_when_yellow_cards_is_none(self) -> None:
        lookup: StatsLookup = {
            (200, "home"): _make_stats(yellow_cards=None),
            (200, "away"): _make_stats(yellow_cards=2),
        }
        assert _label_market_80(200, lookup, "home", "away") is None


# ── Dataset Builder: labels present in rows ────────────────────────

def test_build_feature_rows_includes_45_80_labels() -> None:
    from backend.ml.b3.dataset import build_b3_feature_dataset

    conn = sqlite3.connect(":memory:")
    conn.execute(
        """
        CREATE TABLE fixtures_results (
            fixture_id INTEGER PRIMARY KEY,
            league_id INTEGER NOT NULL,
            season INTEGER NOT NULL,
            kickoff_utc TEXT,
            home_team TEXT NOT NULL,
            away_team TEXT NOT NULL,
            status TEXT NOT NULL,
            goals_home INTEGER,
            goals_away INTEGER
        )
        """
    )
    conn.execute(
        """
        INSERT INTO fixtures_results VALUES
        (1, 78, 2025, '2026-01-01T15:00:00Z', 'TeamA', 'TeamB', 'FT', 2, 1)
        """
    )
    # Provide stats_lookup with corners/cards data
    stats_lookup = {
        (1, "teama"): {"corner_kicks": 6, "yellow_cards": 3,
                       "shots_on_goal": 5, "total_shots": 12, "ball_possession": 55.0,
                       "expected_goals": 1.5, "pass_accuracy": 82.0},
        (1, "teamb"): {"corner_kicks": 5, "yellow_cards": 2,
                       "shots_on_goal": 3, "total_shots": 8, "ball_possession": 45.0,
                       "expected_goals": 0.8, "pass_accuracy": 75.0},
    }
    result = build_b3_feature_dataset(conn, stats_lookup=stats_lookup)
    assert result["used_rows"] >= 1
    row = result["rows"][0]

    # Market 45: 6+5=11 > 9.5 → over
    assert row["label_market_45"] == "over"
    # Market 80: 3+2=5 > 4.5 → over
    assert row["label_market_80"] == "over"


def test_build_feature_rows_45_80_none_without_stats() -> None:
    from backend.ml.b3.dataset import build_b3_feature_dataset

    conn = sqlite3.connect(":memory:")
    conn.execute(
        """
        CREATE TABLE fixtures_results (
            fixture_id INTEGER PRIMARY KEY,
            league_id INTEGER NOT NULL,
            season INTEGER NOT NULL,
            kickoff_utc TEXT,
            home_team TEXT NOT NULL,
            away_team TEXT NOT NULL,
            status TEXT NOT NULL,
            goals_home INTEGER,
            goals_away INTEGER
        )
        """
    )
    conn.execute(
        """
        INSERT INTO fixtures_results VALUES
        (1, 78, 2025, '2026-01-01T15:00:00Z', 'TeamA', 'TeamB', 'FT', 2, 1)
        """
    )
    # No stats_lookup → labels should be None
    result = build_b3_feature_dataset(conn, stats_lookup=None)
    assert result["used_rows"] >= 1
    row = result["rows"][0]
    assert row["label_market_45"] is None
    assert row["label_market_80"] is None


# ── O/U Selection Parsing ──────────────────────────────────────────

class TestParseOuSelection:
    def test_over_9_5(self) -> None:
        d, l = _parse_ou_selection("Over 9.5")
        assert d == "over"
        assert l == 9.5

    def test_under_4_5(self) -> None:
        d, l = _parse_ou_selection("Under 4.5")
        assert d == "under"
        assert l == 4.5

    def test_case_insensitive(self) -> None:
        d, l = _parse_ou_selection("OVER 10.5")
        assert d == "over"
        assert l == 10.5

    def test_invalid_direction(self) -> None:
        d, l = _parse_ou_selection("Home 9.5")
        assert d is None
        assert l is None

    def test_missing_line(self) -> None:
        d, l = _parse_ou_selection("Over")
        assert d is None
        assert l is None


# ── O/U Result Resolution ──────────────────────────────────────────

class TestResultForOu:
    def test_over_wins(self) -> None:
        assert _result_for_ou(10, "over", 9.5) == 1

    def test_over_loses(self) -> None:
        assert _result_for_ou(9, "over", 9.5) == 0

    def test_under_wins(self) -> None:
        assert _result_for_ou(9, "under", 9.5) == 1

    def test_under_loses(self) -> None:
        assert _result_for_ou(10, "under", 9.5) == 0

    def test_integer_line_push(self) -> None:
        # total == line on integer line → push → None
        assert _result_for_ou(10, "over", 10.0) is None
        assert _result_for_ou(10, "under", 10.0) is None

    def test_integer_line_over_wins(self) -> None:
        assert _result_for_ou(11, "over", 10.0) == 1

    def test_integer_line_under_wins(self) -> None:
        assert _result_for_ou(9, "under", 10.0) == 1


# ── _result_for_market (markets 45/80) ─────────────────────────────

class TestResultForMarket45:
    def test_over_9_5_wins(self) -> None:
        r = _result_for_market(45, "Over 9.5", 0, 0, total_corners=10)
        assert r == 1

    def test_over_9_5_loses(self) -> None:
        r = _result_for_market(45, "Over 9.5", 0, 0, total_corners=9)
        assert r == 0

    def test_under_9_5_wins(self) -> None:
        r = _result_for_market(45, "Under 9.5", 0, 0, total_corners=8)
        assert r == 1

    def test_under_9_5_loses(self) -> None:
        r = _result_for_market(45, "Under 9.5", 0, 0, total_corners=12)
        assert r == 0

    def test_none_without_total_corners(self) -> None:
        r = _result_for_market(45, "Over 9.5", 0, 0, total_corners=None)
        assert r is None


class TestResultForMarket80:
    def test_over_4_5_wins(self) -> None:
        r = _result_for_market(80, "Over 4.5", 0, 0, total_yellow_cards=5)
        assert r == 1

    def test_over_4_5_loses(self) -> None:
        r = _result_for_market(80, "Over 4.5", 0, 0, total_yellow_cards=4)
        assert r == 0

    def test_under_4_5_wins(self) -> None:
        r = _result_for_market(80, "Under 4.5", 0, 0, total_yellow_cards=3)
        assert r == 1

    def test_none_without_total_yellow_cards(self) -> None:
        r = _result_for_market(80, "Over 4.5", 0, 0, total_yellow_cards=None)
        assert r is None


# ── Settlement Integration (markets 45/80) ─────────────────────────

def _create_settle_schema(conn: sqlite3.Connection) -> None:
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
        )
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
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE fixture_statistics (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            fixture_id INTEGER NOT NULL,
            team_name TEXT NOT NULL,
            shots_on_goal INTEGER,
            total_shots INTEGER,
            ball_possession REAL,
            corner_kicks INTEGER,
            yellow_cards INTEGER,
            expected_goals REAL,
            pass_accuracy REAL
        )
        """
    )
    conn.commit()


def test_settle_market_45_over_9_5_wins() -> None:
    with tempfile.NamedTemporaryFile(suffix=".db") as tf:
        with sqlite3.connect(tf.name) as conn:
            _create_settle_schema(conn)
            ensure_paper_bets_schema(conn)

            conn.execute(
                "INSERT INTO fixtures_results VALUES (?, ?, ?, ?, ?)",
                (7001, "FT", 2, 1, "2026-03-20T15:00:00+00:00"),
            )
            # Home: 6 corners, Away: 5 corners → total=11 > 9.5
            conn.execute(
                "INSERT INTO fixture_statistics (fixture_id, team_name, corner_kicks, yellow_cards) VALUES (?, ?, ?, ?)",
                (7001, "TeamHome", 6, 2),
            )
            conn.execute(
                "INSERT INTO fixture_statistics (fixture_id, team_name, corner_kicks, yellow_cards) VALUES (?, ?, ?, ?)",
                (7001, "TeamAway", 5, 1),
            )
            conn.execute(
                """
                INSERT INTO paper_bets (
                    snapshot_date, fixture_id, market_id, market_name, selection,
                    bookmaker_exec_id, bookmaker_exec_name, odd_exec, fair_odds, edge, ev_market,
                    kickoff_utc, status_at_pick, picked_at_utc, result, roi, note, execution_status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                ("2026-03-20", 7001, 45, "Corners Over/Under", "Over 9.5", 11, "1xBet",
                 2.00, 1.90, 0.05, 0.06, "2026-03-20T15:00:00+00:00", "NS",
                 "2026-03-20T10:00:00Z", None, None, None, "executed"),
            )
            conn.commit()

            settled = settle_pending_bets(conn)
            assert settled == 1

            row = conn.execute(
                "SELECT result, roi FROM paper_bets WHERE fixture_id = 7001"
            ).fetchone()
            assert row[0] == 1  # Over wins (11 > 9.5)
            assert row[1] == pytest.approx(1.0)  # (2.00 - 1) * 1


def test_settle_market_45_under_9_5_wins() -> None:
    with tempfile.NamedTemporaryFile(suffix=".db") as tf:
        with sqlite3.connect(tf.name) as conn:
            _create_settle_schema(conn)
            ensure_paper_bets_schema(conn)

            conn.execute(
                "INSERT INTO fixtures_results VALUES (?, ?, ?, ?, ?)",
                (7002, "FT", 0, 0, "2026-03-20T15:00:00+00:00"),
            )
            # Home: 3 corners, Away: 4 corners → total=7 < 9.5
            conn.execute(
                "INSERT INTO fixture_statistics (fixture_id, team_name, corner_kicks, yellow_cards) VALUES (?, ?, ?, ?)",
                (7002, "TeamHome", 3, 1),
            )
            conn.execute(
                "INSERT INTO fixture_statistics (fixture_id, team_name, corner_kicks, yellow_cards) VALUES (?, ?, ?, ?)",
                (7002, "TeamAway", 4, 2),
            )
            conn.execute(
                """
                INSERT INTO paper_bets (
                    snapshot_date, fixture_id, market_id, market_name, selection,
                    bookmaker_exec_id, bookmaker_exec_name, odd_exec, fair_odds, edge, ev_market,
                    kickoff_utc, status_at_pick, picked_at_utc, result, roi, note, execution_status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                ("2026-03-20", 7002, 45, "Corners Over/Under", "Under 9.5", 11, "1xBet",
                 1.85, 1.80, 0.04, 0.05, "2026-03-20T15:00:00+00:00", "NS",
                 "2026-03-20T10:00:00Z", None, None, None, "executed"),
            )
            conn.commit()

            settled = settle_pending_bets(conn)
            assert settled == 1

            row = conn.execute(
                "SELECT result, roi FROM paper_bets WHERE fixture_id = 7002"
            ).fetchone()
            assert row[0] == 1  # Under wins (7 < 9.5)
            assert row[1] == pytest.approx(0.85)


def test_settle_market_80_over_4_5_wins() -> None:
    with tempfile.NamedTemporaryFile(suffix=".db") as tf:
        with sqlite3.connect(tf.name) as conn:
            _create_settle_schema(conn)
            ensure_paper_bets_schema(conn)

            conn.execute(
                "INSERT INTO fixtures_results VALUES (?, ?, ?, ?, ?)",
                (7003, "FT", 1, 1, "2026-03-20T15:00:00+00:00"),
            )
            # Home: 3 yellows, Away: 2 yellows → total=5 > 4.5
            conn.execute(
                "INSERT INTO fixture_statistics (fixture_id, team_name, corner_kicks, yellow_cards) VALUES (?, ?, ?, ?)",
                (7003, "TeamHome", 5, 3),
            )
            conn.execute(
                "INSERT INTO fixture_statistics (fixture_id, team_name, corner_kicks, yellow_cards) VALUES (?, ?, ?, ?)",
                (7003, "TeamAway", 4, 2),
            )
            conn.execute(
                """
                INSERT INTO paper_bets (
                    snapshot_date, fixture_id, market_id, market_name, selection,
                    bookmaker_exec_id, bookmaker_exec_name, odd_exec, fair_odds, edge, ev_market,
                    kickoff_utc, status_at_pick, picked_at_utc, result, roi, note, execution_status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                ("2026-03-20", 7003, 80, "Cards Over/Under", "Over 4.5", 11, "1xBet",
                 2.10, 2.00, 0.05, 0.06, "2026-03-20T15:00:00+00:00", "NS",
                 "2026-03-20T10:00:00Z", None, None, None, "executed"),
            )
            conn.commit()

            settled = settle_pending_bets(conn)
            assert settled == 1

            row = conn.execute(
                "SELECT result, roi FROM paper_bets WHERE fixture_id = 7003"
            ).fetchone()
            assert row[0] == 1  # Over wins (5 > 4.5)
            assert row[1] == pytest.approx(1.1)


def test_settle_market_80_under_4_5_wins() -> None:
    with tempfile.NamedTemporaryFile(suffix=".db") as tf:
        with sqlite3.connect(tf.name) as conn:
            _create_settle_schema(conn)
            ensure_paper_bets_schema(conn)

            conn.execute(
                "INSERT INTO fixtures_results VALUES (?, ?, ?, ?, ?)",
                (7004, "FT", 1, 0, "2026-03-20T15:00:00+00:00"),
            )
            # Home: 1 yellow, Away: 2 yellows → total=3 < 4.5
            conn.execute(
                "INSERT INTO fixture_statistics (fixture_id, team_name, corner_kicks, yellow_cards) VALUES (?, ?, ?, ?)",
                (7004, "TeamHome", 4, 1),
            )
            conn.execute(
                "INSERT INTO fixture_statistics (fixture_id, team_name, corner_kicks, yellow_cards) VALUES (?, ?, ?, ?)",
                (7004, "TeamAway", 3, 2),
            )
            conn.execute(
                """
                INSERT INTO paper_bets (
                    snapshot_date, fixture_id, market_id, market_name, selection,
                    bookmaker_exec_id, bookmaker_exec_name, odd_exec, fair_odds, edge, ev_market,
                    kickoff_utc, status_at_pick, picked_at_utc, result, roi, note, execution_status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                ("2026-03-20", 7004, 80, "Cards Over/Under", "Under 4.5", 11, "1xBet",
                 1.75, 1.70, 0.04, 0.05, "2026-03-20T15:00:00+00:00", "NS",
                 "2026-03-20T10:00:00Z", None, None, None, "executed"),
            )
            conn.commit()

            settled = settle_pending_bets(conn)
            assert settled == 1

            row = conn.execute(
                "SELECT result, roi FROM paper_bets WHERE fixture_id = 7004"
            ).fetchone()
            assert row[0] == 1  # Under wins (3 < 4.5)
            assert row[1] == pytest.approx(0.75)


def test_settle_market_45_skips_when_stats_missing() -> None:
    """Market 45 bet should NOT settle if fixture_statistics are missing."""
    with tempfile.NamedTemporaryFile(suffix=".db") as tf:
        with sqlite3.connect(tf.name) as conn:
            _create_settle_schema(conn)
            ensure_paper_bets_schema(conn)

            conn.execute(
                "INSERT INTO fixtures_results VALUES (?, ?, ?, ?, ?)",
                (7005, "FT", 2, 1, "2026-03-20T15:00:00+00:00"),
            )
            # No fixture_statistics rows for this fixture
            conn.execute(
                """
                INSERT INTO paper_bets (
                    snapshot_date, fixture_id, market_id, market_name, selection,
                    bookmaker_exec_id, bookmaker_exec_name, odd_exec, fair_odds, edge, ev_market,
                    kickoff_utc, status_at_pick, picked_at_utc, result, roi, note
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                ("2026-03-20", 7005, 45, "Corners Over/Under", "Over 9.5", 11, "1xBet",
                 2.00, 1.90, 0.05, 0.06, "2026-03-20T15:00:00+00:00", "NS",
                 "2026-03-20T10:00:00Z", None, None, None),
            )
            conn.commit()

            settled = settle_pending_bets(conn)
            assert settled == 0

            row = conn.execute(
                "SELECT result, roi, settlement_blocked_reason FROM paper_bets WHERE fixture_id = 7005"
            ).fetchone()
            assert row[0] is None
            assert row[1] is None
            # Legacy bet (stake_eur=NULL) — pending_execution is not a blocker.
            # Only missing_corners_stats blocks settlement.
            assert row[2] == "missing_corners_stats"

            candidates = list_pending_stats_recovery_candidates(conn)
            assert len(candidates) == 1
            assert candidates[0]["fixture_id"] == 7005
            assert candidates[0]["blocked_reasons"] == ["missing_corners_stats"]


def test_settle_market_45_skips_partial_stats() -> None:
    """Only one team has stats → HAVING COUNT(*) = 2 returns NULL → no settlement."""
    with tempfile.NamedTemporaryFile(suffix=".db") as tf:
        with sqlite3.connect(tf.name) as conn:
            _create_settle_schema(conn)
            ensure_paper_bets_schema(conn)

            conn.execute(
                "INSERT INTO fixtures_results VALUES (?, ?, ?, ?, ?)",
                (7006, "FT", 1, 0, "2026-03-20T15:00:00+00:00"),
            )
            # Only one team's stats
            conn.execute(
                "INSERT INTO fixture_statistics (fixture_id, team_name, corner_kicks, yellow_cards) VALUES (?, ?, ?, ?)",
                (7006, "TeamHome", 6, 2),
            )
            conn.execute(
                """
                INSERT INTO paper_bets (
                    snapshot_date, fixture_id, market_id, market_name, selection,
                    bookmaker_exec_id, bookmaker_exec_name, odd_exec, fair_odds, edge, ev_market,
                    kickoff_utc, status_at_pick, picked_at_utc, result, roi, note
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                ("2026-03-20", 7006, 45, "Corners Over/Under", "Over 9.5", 11, "1xBet",
                 2.00, 1.90, 0.05, 0.06, "2026-03-20T15:00:00+00:00", "NS",
                 "2026-03-20T10:00:00Z", None, None, None),
            )
            conn.commit()

            settled = settle_pending_bets(conn)
            assert settled == 0

            row = conn.execute(
                "SELECT settlement_blocked_reason FROM paper_bets WHERE fixture_id = 7006"
            ).fetchone()
            # Legacy bet (stake_eur=NULL) — pending_execution is not a blocker.
            assert row[0] == "missing_corners_stats"


def test_settle_integer_line_push() -> None:
    """Over/Under on integer line where total == line → push → void (None)."""
    with tempfile.NamedTemporaryFile(suffix=".db") as tf:
        with sqlite3.connect(tf.name) as conn:
            _create_settle_schema(conn)
            ensure_paper_bets_schema(conn)

            conn.execute(
                "INSERT INTO fixtures_results VALUES (?, ?, ?, ?, ?)",
                (7007, "FT", 1, 1, "2026-03-20T15:00:00+00:00"),
            )
            # Home: 5 corners, Away: 5 corners → total=10 == 10.0 → push
            conn.execute(
                "INSERT INTO fixture_statistics (fixture_id, team_name, corner_kicks, yellow_cards) VALUES (?, ?, ?, ?)",
                (7007, "TeamHome", 5, 2),
            )
            conn.execute(
                "INSERT INTO fixture_statistics (fixture_id, team_name, corner_kicks, yellow_cards) VALUES (?, ?, ?, ?)",
                (7007, "TeamAway", 5, 1),
            )
            conn.execute(
                """
                INSERT INTO paper_bets (
                    snapshot_date, fixture_id, market_id, market_name, selection,
                    bookmaker_exec_id, bookmaker_exec_name, odd_exec, fair_odds, edge, ev_market,
                    kickoff_utc, status_at_pick, picked_at_utc, result, roi, note
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                ("2026-03-20", 7007, 45, "Corners Over/Under", "Over 10.0", 11, "1xBet",
                 2.00, 1.90, 0.05, 0.06, "2026-03-20T15:00:00+00:00", "NS",
                 "2026-03-20T10:00:00Z", None, None, None),
            )
            conn.commit()

            settled = settle_pending_bets(conn)
            # Push → settled as void (result=0, roi=0) — no bankroll impact
            assert settled == 1
            row = conn.execute(
                "SELECT result, roi FROM paper_bets WHERE fixture_id = 7007"
            ).fetchone()
            assert row[0] == 0
            assert abs(row[1]) < 1e-9


# ── Training: label key dispatch ───────────────────────────────────

def test_label_key_for_market_45_and_80() -> None:
    from backend.ml.b3.training import _label_key_for_market

    assert _label_key_for_market(45) == "label_market_45"
    assert _label_key_for_market(80) == "label_market_80"


def test_train_all_markets_skips_derived_gracefully() -> None:
    """Markets 10 and 31 are derived from Market 1; train_all_markets must not crash."""
    from backend.ml.b3.training import train_all_markets

    # Minimal row that will fail for all markets (no labels) — the point is
    # that derived markets (10, 31) should skip with DERIVED_MARKET_NO_DEDICATED_MODEL.
    result = train_all_markets([], seed=42)
    for market_str in ("10", "31"):
        if market_str in result["markets"]:
            assert result["markets"][market_str]["status"] == "skipped"


def test_train_market_45_filters_none_labels() -> None:
    """Rows with label_market_45=None should be filtered out, resulting in 'skipped'."""
    from backend.ml.b3.training import train_market_calibrated_model

    rows = [
        {"label_market_45": None, "fixture_id": 1},
        {"label_market_45": None, "fixture_id": 2},
    ]
    result = train_market_calibrated_model(rows, market_id=45, seed=42)
    assert result["status"] == "skipped"
    assert result["skip_reason"] == "NO_LABELED_ROWS"


# ── Value Report: _decode_model_probs for binary O/U ──────────────

def test_decode_model_probs_market_45_and_80() -> None:
    from backend.services.value_report_service import _decode_model_probs

    raw_proba = [0.55, 0.45]  # [over, under]
    class_order = ["over", "under"]

    result_45 = _decode_model_probs(45, class_order=class_order, raw_proba=raw_proba)
    assert result_45 is not None
    assert abs(result_45["over"] - 0.55) < 1e-9
    assert abs(result_45["under"] - 0.45) < 1e-9

    result_80 = _decode_model_probs(80, class_order=class_order, raw_proba=raw_proba)
    assert result_80 is not None
    assert abs(result_80["over"] - 0.55) < 1e-9
    assert abs(result_80["under"] - 0.45) < 1e-9
