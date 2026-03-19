# tests/test_agents_market_unit.py
"""Unit tests for MarketAgent.

Validates: implied probability calculation, overround deduction,
anomaly detection, and correct AgentAnalysis output.
"""
import sqlite3

import pytest

from backend.agents.market_agent import (
    MarketAgent,
    _compute_implied_probs,
    _detect_market_anomaly,
    _market_prediction,
    ANOMALY_DIVERGENCE_THRESHOLD,
)
from backend.agents.schemas import AgentAnalysis, AgentRole, MarketType


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _create_test_db(tmp_path):
    """Create a DB with fixtures_results and odds_snapshots."""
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
            captured_at_utc TEXT NOT NULL,
            is_closing INTEGER NOT NULL DEFAULT 0,
            source TEXT NOT NULL,
            raw_json TEXT NOT NULL
        )
    """)
    return conn


def _insert_fixture(conn, fid, home, away, league=78):
    conn.execute(
        "INSERT INTO fixtures_results VALUES (?,?,?,?,2024,?,?,?,?)",
        (fid, home, away, league, "2024-03-10T15:00:00Z", "NS", None, None),
    )


def _insert_odds(conn, fid, market_id, selection, odds, bookie_id=11):
    conn.execute(
        "INSERT OR REPLACE INTO odds_snapshots "
        "(fixture_id, market_id, market_key, line, selection_key, "
        "provider_selection, bookmaker_id, bookmaker_name, odds, "
        "captured_at_utc, is_closing, source, raw_json) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (fid, market_id, "match_1x2", None if market_id == 1 else 2.5,
         selection, selection, bookie_id, "1xBet", odds,
         "2024-03-10T12:00:00Z", 0, "api_football", "{}"),
    )


# ---------------------------------------------------------------------------
# Implied probability calculation
# ---------------------------------------------------------------------------

class TestImpliedProbs:

    def test_basic_1x2(self):
        """Standard 1x2 odds → correct devigged probs summing to 1."""
        odds_rows = [
            {"selection_key": "home", "bookmaker_id": 11, "odds": 2.0, "is_closing": False},
            {"selection_key": "draw", "bookmaker_id": 11, "odds": 3.5, "is_closing": False},
            {"selection_key": "away", "bookmaker_id": 11, "odds": 3.5, "is_closing": False},
        ]
        probs, overround = _compute_implied_probs(odds_rows)

        assert abs(sum(probs.values()) - 1.0) < 1e-6
        assert overround > 1.0  # bookmaker margin
        assert probs["home"] > probs["draw"]

    def test_multiple_bookmakers_averaged(self):
        """Multiple bookmakers → odds are averaged before devigging."""
        odds_rows = [
            {"selection_key": "home", "bookmaker_id": 11, "odds": 2.0, "is_closing": False},
            {"selection_key": "home", "bookmaker_id": 4, "odds": 2.2, "is_closing": False},
            {"selection_key": "draw", "bookmaker_id": 11, "odds": 3.5, "is_closing": False},
            {"selection_key": "draw", "bookmaker_id": 4, "odds": 3.3, "is_closing": False},
            {"selection_key": "away", "bookmaker_id": 11, "odds": 3.5, "is_closing": False},
            {"selection_key": "away", "bookmaker_id": 4, "odds": 3.5, "is_closing": False},
        ]
        probs, overround = _compute_implied_probs(odds_rows)
        assert abs(sum(probs.values()) - 1.0) < 1e-6
        assert len(probs) == 3

    def test_binary_market(self):
        """O/U or BTTS → two selections summing to 1."""
        odds_rows = [
            {"selection_key": "over", "bookmaker_id": 11, "odds": 1.90, "is_closing": False},
            {"selection_key": "under", "bookmaker_id": 11, "odds": 1.90, "is_closing": False},
        ]
        probs, overround = _compute_implied_probs(odds_rows)
        assert abs(sum(probs.values()) - 1.0) < 1e-6
        assert abs(probs["over"] - 0.5) < 0.01

    def test_empty_odds(self):
        """No odds → empty probs, overround = 1.0."""
        probs, overround = _compute_implied_probs([])
        assert probs == {}
        assert overround == 1.0


# ---------------------------------------------------------------------------
# Market prediction extraction
# ---------------------------------------------------------------------------

class TestMarketPrediction:

    def test_match_winner_returns_home(self):
        probs = {"home": 0.45, "draw": 0.28, "away": 0.27}
        assert _market_prediction(probs, MarketType.MATCH_WINNER) == 0.45

    def test_over_under_returns_over(self):
        probs = {"over": 0.55, "under": 0.45}
        assert _market_prediction(probs, MarketType.OVER_UNDER_25) == 0.55

    def test_btts_returns_yes(self):
        probs = {"yes": 0.60, "no": 0.40}
        assert _market_prediction(probs, MarketType.BTTS) == 0.60


# ---------------------------------------------------------------------------
# Market anomaly detection
# ---------------------------------------------------------------------------

class TestMarketAnomaly:

    def test_no_anomaly_normal_odds(self):
        """Normal implied prob close to league baseline → no anomaly."""
        probs = {"home": 0.45, "draw": 0.27, "away": 0.28}
        result = _detect_market_anomaly(probs, MarketType.MATCH_WINNER, league_id=78)
        assert result is None

    def test_anomaly_extreme_favorite(self):
        """Implied P(home) = 0.85 vs baseline 0.44 → anomaly."""
        probs = {"home": 0.85, "draw": 0.10, "away": 0.05}
        result = _detect_market_anomaly(probs, MarketType.MATCH_WINNER, league_id=78)
        assert result is not None
        assert "anomaly" in result.lower()

    def test_anomaly_ou_extreme(self):
        """Implied P(over) = 0.80 vs baseline 0.52 → anomaly."""
        probs = {"over": 0.80, "under": 0.20}
        result = _detect_market_anomaly(probs, MarketType.OVER_UNDER_25, league_id=39)
        assert result is not None

    def test_no_anomaly_ou_normal(self):
        """Implied P(over) = 0.55 vs baseline 0.52 → no anomaly."""
        probs = {"over": 0.55, "under": 0.45}
        result = _detect_market_anomaly(probs, MarketType.OVER_UNDER_25, league_id=39)
        assert result is None

    def test_unknown_league_uses_default(self):
        """Unknown league → uses default baseline."""
        probs = {"home": 0.45, "draw": 0.27, "away": 0.28}
        result = _detect_market_anomaly(probs, MarketType.MATCH_WINNER, league_id=999)
        assert result is None


# ---------------------------------------------------------------------------
# MarketAgent.analyze with DB
# ---------------------------------------------------------------------------

class TestMarketAgentAnalyze:

    def test_returns_valid_analysis(self, tmp_path):
        """With odds data, returns a valid AgentAnalysis."""
        conn = _create_test_db(tmp_path)
        _insert_fixture(conn, 100, "Bayern", "Dortmund")
        _insert_odds(conn, 100, 1, "home", 2.10)
        _insert_odds(conn, 100, 1, "draw", 3.40)
        _insert_odds(conn, 100, 1, "away", 3.50)
        conn.commit()

        agent = MarketAgent()
        result = agent.analyze(conn, fixture_id=100, market_id=MarketType.MATCH_WINNER)

        assert isinstance(result, AgentAnalysis)
        assert result.agent_id == AgentRole.MARKET
        assert result.match_id == "fixture_100"
        assert 0.0 <= result.prediction <= 1.0
        assert "overround" in result.metadata
        assert "devig_probs" in result.metadata
        conn.close()

    def test_returns_none_without_odds(self, tmp_path):
        """No odds + no decimal_odds → returns None."""
        conn = _create_test_db(tmp_path)
        _insert_fixture(conn, 100, "Bayern", "Dortmund")
        conn.commit()

        agent = MarketAgent()
        result = agent.analyze(conn, fixture_id=100, market_id=MarketType.MATCH_WINNER)
        assert result is None
        conn.close()

    def test_fallback_to_execution_odds(self, tmp_path):
        """No DB odds but decimal_odds provided → fallback with low confidence."""
        conn = _create_test_db(tmp_path)
        _insert_fixture(conn, 100, "Bayern", "Dortmund")
        conn.commit()

        agent = MarketAgent()
        result = agent.analyze(
            conn, fixture_id=100, market_id=MarketType.MATCH_WINNER,
            decimal_odds=2.10,
        )
        assert isinstance(result, AgentAnalysis)
        assert result.confidence == 0.3  # low confidence fallback
        assert result.metadata.get("source") == "execution_odds_fallback"
        conn.close()

    def test_detects_anomaly_extreme_odds(self, tmp_path):
        """Extreme favorite odds → anomaly_flag=True."""
        conn = _create_test_db(tmp_path)
        _insert_fixture(conn, 100, "Bayern", "Dortmund")
        # Extreme: home at 1.05 odds → implied 95%
        _insert_odds(conn, 100, 1, "home", 1.05)
        _insert_odds(conn, 100, 1, "draw", 15.0)
        _insert_odds(conn, 100, 1, "away", 25.0)
        conn.commit()

        agent = MarketAgent()
        result = agent.analyze(conn, fixture_id=100, market_id=MarketType.MATCH_WINNER)

        assert isinstance(result, AgentAnalysis)
        assert result.anomaly_flag is True
        assert "anomaly" in result.anomaly_context.lower()
        conn.close()

    def test_over_under_market(self, tmp_path):
        """Market 5 (O/U 2.5) works correctly."""
        conn = _create_test_db(tmp_path)
        _insert_fixture(conn, 100, "Bayern", "Dortmund")
        _insert_odds(conn, 100, 5, "over", 1.85, bookie_id=11)
        _insert_odds(conn, 100, 5, "under", 2.00, bookie_id=11)
        conn.commit()

        agent = MarketAgent()
        result = agent.analyze(conn, fixture_id=100, market_id=MarketType.OVER_UNDER_25)

        assert isinstance(result, AgentAnalysis)
        assert result.market_id == MarketType.OVER_UNDER_25
        assert result.prediction > 0.5  # over is favored
        conn.close()

    def test_multiple_bookmakers_increase_confidence(self, tmp_path):
        """More bookmakers → higher confidence."""
        conn = _create_test_db(tmp_path)
        _insert_fixture(conn, 100, "Bayern", "Dortmund")
        # 3 bookmakers
        for bookie in [11, 4, 6]:
            _insert_odds(conn, 100, 1, "home", 2.10, bookie_id=bookie)
            _insert_odds(conn, 100, 1, "draw", 3.40, bookie_id=bookie)
            _insert_odds(conn, 100, 1, "away", 3.50, bookie_id=bookie)
        conn.commit()

        agent = MarketAgent()
        result = agent.analyze(conn, fixture_id=100, market_id=MarketType.MATCH_WINNER)

        assert isinstance(result, AgentAnalysis)
        assert result.confidence >= 0.7  # 0.4 + 3*0.1
        conn.close()

    def test_returns_none_missing_fixture(self, tmp_path):
        """Fixture not in DB → None (no league to resolve)."""
        conn = _create_test_db(tmp_path)
        agent = MarketAgent()
        result = agent.analyze(conn, fixture_id=9999, market_id=MarketType.MATCH_WINNER)
        assert result is None
        conn.close()
