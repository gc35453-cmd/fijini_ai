# tests/test_agents_tactical_unit.py
"""Unit tests for TacticalAgent.

Validates: xG-based prediction, anomaly detection, graceful handling
of missing data, and correct AgentAnalysis output.
"""
import sqlite3

import pytest

from backend.agents.tactical_agent import (
    TacticalAgent,
    _avg,
    _compute_tactical_prediction,
    _detect_xg_anomaly,
    MIN_RECENT_MATCHES,
    XG_DIVERGENCE_THRESHOLD,
)
from backend.agents.schemas import AgentAnalysis, AgentRole, MarketType


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _create_test_db(tmp_path):
    """Create an in-memory DB with fixtures_results and fixture_statistics."""
    db_path = str(tmp_path / "test.db")
    conn = sqlite3.connect(db_path)

    conn.execute("""
        CREATE TABLE fixtures_results (
            fixture_id INTEGER PRIMARY KEY,
            home_team TEXT, away_team TEXT,
            league_id INTEGER, season INTEGER,
            kickoff_utc TEXT, status TEXT,
            goals_home INTEGER, goals_away INTEGER
        )
    """)
    conn.execute("""
        CREATE TABLE fixture_statistics (
            fixture_id INTEGER NOT NULL,
            team_id INTEGER NOT NULL,
            team_name TEXT NOT NULL,
            shots_on_goal INTEGER,
            total_shots INTEGER,
            ball_possession REAL,
            corner_kicks INTEGER,
            yellow_cards INTEGER,
            expected_goals REAL,
            pass_accuracy REAL,
            ingested_at_utc TEXT NOT NULL,
            PRIMARY KEY (fixture_id, team_id)
        )
    """)
    return conn


def _insert_fixture(conn, fid, home, away, league=78, goals_h=1, goals_a=1):
    conn.execute(
        "INSERT INTO fixtures_results VALUES (?,?,?,?,2024,?,?,?,?)",
        (fid, home, away, league, f"2024-01-{fid:02d}T15:00:00Z", "FT", goals_h, goals_a),
    )


def _insert_stats(conn, fid, team_name, team_id=1, xg=1.5, sog=5, poss=55.0):
    conn.execute(
        "INSERT INTO fixture_statistics VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (fid, team_id, team_name, sog, sog + 5, poss, 5, 2, xg, 80.0,
         "2024-01-01T00:00:00Z"),
    )


# ---------------------------------------------------------------------------
# Helper function tests
# ---------------------------------------------------------------------------

class TestAvg:
    def test_normal(self):
        assert _avg([1.0, 2.0, 3.0]) == 2.0

    def test_with_nones(self):
        assert _avg([1.0, None, 3.0]) == 2.0

    def test_all_nones(self):
        assert _avg([None, None]) == 0.0

    def test_empty(self):
        assert _avg([]) == 0.0


# ---------------------------------------------------------------------------
# Tactical prediction
# ---------------------------------------------------------------------------

class TestTacticalPrediction:

    def test_home_stronger_market_1(self):
        """Home team with higher xG → prediction > 0.5."""
        home = [{"expected_goals": 2.0, "shots_on_goal": 7, "ball_possession": 60}]
        away = [{"expected_goals": 0.8, "shots_on_goal": 3, "ball_possession": 40}]
        pred, conf = _compute_tactical_prediction(home, away, MarketType.MATCH_WINNER)
        assert pred > 0.5

    def test_equal_teams(self):
        """Equal stats → prediction ≈ 0.5."""
        stats = [{"expected_goals": 1.5, "shots_on_goal": 5, "ball_possession": 50}]
        pred, conf = _compute_tactical_prediction(stats, stats, MarketType.MATCH_WINNER)
        assert abs(pred - 0.5) < 0.05

    def test_over_under_high_xg(self):
        """High combined xG → higher P(over 2.5)."""
        high = [{"expected_goals": 2.5, "shots_on_goal": 8, "ball_possession": 55}]
        low = [{"expected_goals": 0.5, "shots_on_goal": 2, "ball_possession": 45}]
        pred_high, _ = _compute_tactical_prediction(high, high, MarketType.OVER_UNDER_25)
        pred_low, _ = _compute_tactical_prediction(low, low, MarketType.OVER_UNDER_25)
        assert pred_high > pred_low

    def test_btts_both_score(self):
        """Both teams with decent xG → higher P(BTTS)."""
        good = [{"expected_goals": 1.5, "shots_on_goal": 5, "ball_possession": 50}]
        bad = [{"expected_goals": 0.3, "shots_on_goal": 1, "ball_possession": 30}]
        pred_good, _ = _compute_tactical_prediction(good, good, MarketType.BTTS)
        pred_bad, _ = _compute_tactical_prediction(good, bad, MarketType.BTTS)
        assert pred_good > pred_bad

    def test_prediction_clamped(self):
        """Prediction always in [0, 1]."""
        extreme = [{"expected_goals": 10.0, "shots_on_goal": 20, "ball_possession": 90}]
        pred, _ = _compute_tactical_prediction(extreme, extreme, MarketType.OVER_UNDER_25)
        assert 0.0 <= pred <= 1.0


# ---------------------------------------------------------------------------
# xG anomaly detection
# ---------------------------------------------------------------------------

class TestXGAnomaly:

    def test_no_anomaly_when_aligned(self):
        """xG ≈ actual goals → no anomaly."""
        stats = [
            {"expected_goals": 1.5, "team_name": "Team A", "home_team": "Team A",
             "goals_home": 1, "goals_away": 0},
            {"expected_goals": 1.3, "team_name": "Team A", "home_team": "Team A",
             "goals_home": 2, "goals_away": 1},
            {"expected_goals": 1.4, "team_name": "Team A", "home_team": "Team A",
             "goals_home": 1, "goals_away": 0},
        ]
        result = _detect_xg_anomaly(stats, "Home")
        assert result is None

    def test_anomaly_when_underperforming(self):
        """xG >> actual goals → anomaly detected."""
        stats = [
            {"expected_goals": 2.5, "team_name": "Team A", "home_team": "Team A",
             "goals_home": 0, "goals_away": 1},
            {"expected_goals": 2.0, "team_name": "Team A", "home_team": "Team A",
             "goals_home": 1, "goals_away": 0},
            {"expected_goals": 2.3, "team_name": "Team A", "home_team": "Team A",
             "goals_home": 0, "goals_away": 2},
        ]
        result = _detect_xg_anomaly(stats, "Home")
        assert result is not None
        assert "underperforming" in result.lower()

    def test_not_enough_data(self):
        """Fewer than MIN_RECENT_MATCHES → no anomaly."""
        stats = [
            {"expected_goals": 3.0, "team_name": "Team A", "home_team": "Team A",
             "goals_home": 0, "goals_away": 0},
        ]
        result = _detect_xg_anomaly(stats, "Home")
        assert result is None


# ---------------------------------------------------------------------------
# TacticalAgent.analyze with real DB
# ---------------------------------------------------------------------------

class TestTacticalAgentAnalyze:

    def test_returns_valid_analysis(self, tmp_path):
        """With sufficient data, returns a valid AgentAnalysis."""
        conn = _create_test_db(tmp_path)
        # Insert 5 past fixtures for each team.
        for i in range(1, 6):
            _insert_fixture(conn, i, "Bayern", "Dortmund", goals_h=2, goals_a=1)
            _insert_stats(conn, i, "Bayern", team_id=1, xg=1.8, sog=6)
            _insert_stats(conn, i, "Dortmund", team_id=2, xg=1.2, sog=4)
        # Target fixture (future).
        _insert_fixture(conn, 100, "Bayern", "Dortmund")
        conn.commit()

        agent = TacticalAgent()
        result = agent.analyze(conn, fixture_id=100, market_id=MarketType.MATCH_WINNER)

        assert isinstance(result, AgentAnalysis)
        assert result.agent_id == AgentRole.TACTICAL
        assert result.match_id == "fixture_100"
        assert 0.0 <= result.prediction <= 1.0
        assert 0.0 <= result.confidence <= 1.0
        assert "home_avg_xg" in result.metadata
        conn.close()

    def test_returns_none_without_data(self, tmp_path):
        """No stats → returns None."""
        conn = _create_test_db(tmp_path)
        _insert_fixture(conn, 100, "Bayern", "Dortmund")
        conn.commit()

        agent = TacticalAgent()
        result = agent.analyze(conn, fixture_id=100, market_id=MarketType.MATCH_WINNER)
        assert result is None
        conn.close()

    def test_returns_none_for_missing_fixture(self, tmp_path):
        """Fixture not in DB → returns None."""
        conn = _create_test_db(tmp_path)
        agent = TacticalAgent()
        result = agent.analyze(conn, fixture_id=9999, market_id=MarketType.MATCH_WINNER)
        assert result is None
        conn.close()

    def test_detects_xg_anomaly(self, tmp_path):
        """Team underperforming xG → anomaly_flag=True."""
        conn = _create_test_db(tmp_path)
        for i in range(1, 6):
            _insert_fixture(conn, i, "Bayern", "Dortmund", goals_h=0, goals_a=1)
            _insert_stats(conn, i, "Bayern", team_id=1, xg=2.5, sog=8)
            _insert_stats(conn, i, "Dortmund", team_id=2, xg=0.8, sog=3)
        _insert_fixture(conn, 100, "Bayern", "Dortmund")
        conn.commit()

        agent = TacticalAgent()
        result = agent.analyze(conn, fixture_id=100, market_id=MarketType.MATCH_WINNER)

        assert isinstance(result, AgentAnalysis)
        assert result.anomaly_flag is True
        assert "underperforming" in result.anomaly_context.lower()
        conn.close()

    def test_all_markets(self, tmp_path):
        """Agent works for all 3 markets."""
        conn = _create_test_db(tmp_path)
        for i in range(1, 6):
            _insert_fixture(conn, i, "Bayern", "Dortmund")
            _insert_stats(conn, i, "Bayern", team_id=1)
            _insert_stats(conn, i, "Dortmund", team_id=2)
        _insert_fixture(conn, 100, "Bayern", "Dortmund")
        conn.commit()

        agent = TacticalAgent()
        for market in MarketType:
            result = agent.analyze(conn, fixture_id=100, market_id=market)
            assert isinstance(result, AgentAnalysis)
            assert result.market_id == market
        conn.close()
