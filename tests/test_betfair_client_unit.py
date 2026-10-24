"""Unit tests for backend.services.betfair_client — pure functions only.

No Betfair API calls are made; we test line extraction, selection key
normalisation, team name normalisation, fixture matching, and the
market type mapping correctness.
"""

import sqlite3

import pytest


# ---------------------------------------------------------------------------
# _extract_line
# ---------------------------------------------------------------------------

class TestExtractLine:
    """Verify O/U line extraction from Betfair market type codes."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from backend.services.betfair_client import _extract_line
        self.extract = _extract_line

    # Goals O/U
    def test_goals_05(self):
        assert self.extract("OVER_UNDER_05") == 0.5

    def test_goals_15(self):
        assert self.extract("OVER_UNDER_15") == 1.5

    def test_goals_25(self):
        assert self.extract("OVER_UNDER_25") == 2.5

    def test_goals_35(self):
        assert self.extract("OVER_UNDER_35") == 3.5

    def test_goals_45(self):
        assert self.extract("OVER_UNDER_45") == 4.5

    def test_goals_55(self):
        assert self.extract("OVER_UNDER_55") == 5.5

    def test_goals_65(self):
        assert self.extract("OVER_UNDER_65") == 6.5

    def test_goals_75(self):
        assert self.extract("OVER_UNDER_75") == 7.5

    def test_goals_85(self):
        assert self.extract("OVER_UNDER_85") == 8.5

    # Corners O/U
    def test_corners_55(self):
        assert self.extract("OVER_UNDER_55_CORNR") == 5.5

    def test_corners_85(self):
        assert self.extract("OVER_UNDER_85_CORNR") == 8.5

    def test_corners_95(self):
        assert self.extract("OVER_UNDER_95_CORNR") == 9.5

    def test_corners_105(self):
        assert self.extract("OVER_UNDER_105_CORNR") == 10.5

    def test_corners_115(self):
        assert self.extract("OVER_UNDER_115_CORNR") == 11.5

    def test_corners_135(self):
        assert self.extract("OVER_UNDER_135_CORNR") == 13.5

    # Cards O/U
    def test_cards_25(self):
        assert self.extract("OVER_UNDER_25_CARDS") == 2.5

    def test_cards_35(self):
        assert self.extract("OVER_UNDER_35_CARDS") == 3.5

    def test_cards_45(self):
        assert self.extract("OVER_UNDER_45_CARDS") == 4.5

    def test_cards_65(self):
        assert self.extract("OVER_UNDER_65_CARDS") == 6.5

    # Non-O/U market types → None
    def test_match_odds_returns_none(self):
        assert self.extract("MATCH_ODDS") is None

    def test_both_teams_returns_none(self):
        assert self.extract("BOTH_TEAMS_TO_SCORE") is None

    def test_asian_handicap_returns_none(self):
        assert self.extract("ASIAN_HANDICAP") is None

    def test_double_chance_returns_none(self):
        assert self.extract("DOUBLE_CHANCE") is None


# ---------------------------------------------------------------------------
# MARKET_TYPE_TO_ID correctness
# ---------------------------------------------------------------------------

class TestMarketTypeMapping:
    """Verify that excluded market types are not in the mapping."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from backend.services.betfair_client import MARKET_TYPE_TO_ID
        self.mapping = MARKET_TYPE_TO_ID

    def test_corner_odds_excluded(self):
        assert "CORNER_ODDS" not in self.mapping

    def test_booking_odds_excluded(self):
        assert "BOOKING_ODDS" not in self.mapping

    def test_sending_off_excluded(self):
        assert "SENDING_OFF" not in self.mapping

    def test_corner_match_bet_excluded(self):
        assert "CORNER_MATCH_BET" not in self.mapping

    def test_booking_match_bet_excluded(self):
        assert "BOOKING_MATCH_BET" not in self.mapping

    def test_cards_ou_present(self):
        for code in ("OVER_UNDER_25_CARDS", "OVER_UNDER_35_CARDS",
                      "OVER_UNDER_45_CARDS", "OVER_UNDER_65_CARDS"):
            assert self.mapping[code] == 80, f"{code} should map to M80"

    def test_corners_ou_present(self):
        for code in ("OVER_UNDER_55_CORNR", "OVER_UNDER_85_CORNR",
                      "OVER_UNDER_95_CORNR", "OVER_UNDER_105_CORNR",
                      "OVER_UNDER_115_CORNR", "OVER_UNDER_135_CORNR"):
            assert self.mapping[code] == 45, f"{code} should map to M45"

    def test_asian_handicap_present(self):
        assert self.mapping["ASIAN_HANDICAP"] == 31


# ---------------------------------------------------------------------------
# _normalize_selection_key
# ---------------------------------------------------------------------------

class TestNormalizeSelectionKey:
    """Verify selection key normalisation for each market type."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from backend.services.betfair_client import _normalize_selection_key
        self.normalize = _normalize_selection_key

    # M1 — Match Odds
    def test_m1_draw(self):
        assert self.normalize("MATCH_ODDS", "The Draw", 1) == ("draw", "Draw")

    def test_m1_draw_variant(self):
        assert self.normalize("MATCH_ODDS", "Draw", 1) == ("draw", "Draw")

    def test_m1_team_name_passthrough(self):
        key, prov = self.normalize("MATCH_ODDS", "Bayern Munich", 1)
        assert key == "bayern munich"
        assert prov == "Bayern Munich"

    # M8 — BTTS
    def test_m8_yes(self):
        assert self.normalize("BOTH_TEAMS_TO_SCORE", "Yes", 8) == ("yes", "Yes")

    def test_m8_no(self):
        assert self.normalize("BOTH_TEAMS_TO_SCORE", "No", 8) == ("no", "No")

    # M10 — Double Chance
    def test_m10_home_draw(self):
        key, _ = self.normalize("DOUBLE_CHANCE", "Home or Draw", 10)
        assert key == "home_draw"

    def test_m10_home_away(self):
        key, _ = self.normalize("DOUBLE_CHANCE", "Home or Away", 10)
        assert key == "home_away"

    def test_m10_draw_away(self):
        key, _ = self.normalize("DOUBLE_CHANCE", "Draw or Away", 10)
        assert key == "draw_away"

    # M5 — Goals O/U
    def test_m5_over(self):
        key, _ = self.normalize("OVER_UNDER_25", "Over 2.5 Goals", 5)
        assert key == "over"

    def test_m5_under(self):
        key, _ = self.normalize("OVER_UNDER_25", "Under 2.5 Goals", 5)
        assert key == "under"

    # M45 — Corners O/U
    def test_m45_over(self):
        key, _ = self.normalize("OVER_UNDER_105_CORNR", "Over 10.5 Corners", 45)
        assert key == "over"

    def test_m45_under(self):
        key, _ = self.normalize("OVER_UNDER_105_CORNR", "Under 10.5 Corners", 45)
        assert key == "under"

    # M80 — Cards O/U
    def test_m80_over(self):
        key, _ = self.normalize("OVER_UNDER_35_CARDS", "Over 3.5 Cards", 80)
        assert key == "over"

    def test_m80_under(self):
        key, _ = self.normalize("OVER_UNDER_35_CARDS", "Under 3.5 Cards", 80)
        assert key == "under"


# ---------------------------------------------------------------------------
# _normalize_team
# ---------------------------------------------------------------------------

class TestNormalizeTeam:
    @pytest.fixture(autouse=True)
    def _import(self):
        from backend.services.betfair_client import _normalize_team
        self.normalize = _normalize_team

    def test_strips_fc_suffix(self):
        assert self.normalize("Liverpool FC") == "liverpool"

    def test_strips_sc_suffix(self):
        assert self.normalize("Freiburg SC") == "freiburg"

    def test_strips_afc_suffix(self):
        assert self.normalize("Bournemouth AFC") == "bournemouth"

    def test_collapses_whitespace(self):
        assert self.normalize("  Real   Madrid  ") == "real madrid"

    def test_no_suffix_passthrough(self):
        assert self.normalize("Bayern Munich") == "bayern munich"

    def test_suffix_in_middle_not_stripped(self):
        # "fc" in the middle should NOT be stripped
        assert self.normalize("FC Barcelona") == "fc barcelona"


# ---------------------------------------------------------------------------
# match_betfair_to_fixtures — league cross-check
# ---------------------------------------------------------------------------

class TestMatchBetfairToFixtures:
    """Verify fixture matching including league cross-check."""

    @pytest.fixture
    def conn(self):
        db = sqlite3.connect(":memory:")
        db.execute("""
            CREATE TABLE fixtures_results (
                fixture_id INTEGER PRIMARY KEY,
                home_team TEXT,
                away_team TEXT,
                league_id INTEGER,
                kickoff_utc TEXT,
                status TEXT
            )
        """)
        db.executemany(
            "INSERT INTO fixtures_results VALUES (?, ?, ?, ?, ?, ?)",
            [
                (1001, "Bayern Munich", "Borussia Dortmund", 78, "2026-04-10T18:00:00Z", "NS"),
                (1002, "Real Madrid", "Barcelona", 140, "2026-04-10T20:00:00Z", "NS"),
                (1003, "SSC Napoli", "Inter Milan", 135, "2026-04-10T19:00:00Z", "NS"),
                # Finished fixture should NOT match
                (1004, "Liverpool", "Arsenal", 39, "2026-04-09T15:00:00Z", "FT"),
                # Same-ish name in a different league
                (1005, "Porto", "Benfica", 94, "2026-04-10T20:00:00Z", "NS"),
            ],
        )
        db.commit()
        return db

    def test_exact_match(self, conn):
        from backend.services.betfair_client import match_betfair_to_fixtures

        rows = [{"home_team": "Bayern Munich", "away_team": "Borussia Dortmund", "league_id": 78}]
        result = match_betfair_to_fixtures(conn, rows)
        assert list(result.values()) == [1001]

    def test_substring_match(self, conn):
        from backend.services.betfair_client import match_betfair_to_fixtures

        rows = [{"home_team": "Napoli", "away_team": "Inter", "league_id": 135}]
        result = match_betfair_to_fixtures(conn, rows)
        assert list(result.values()) == [1003]

    def test_finished_fixture_excluded(self, conn):
        from backend.services.betfair_client import match_betfair_to_fixtures

        rows = [{"home_team": "Liverpool", "away_team": "Arsenal", "league_id": 39}]
        result = match_betfair_to_fixtures(conn, rows)
        assert len(result) == 0

    def test_league_crosscheck_prevents_false_match(self, conn):
        """Substring match for 'Porto' should only match league 94, not others."""
        from backend.services.betfair_client import match_betfair_to_fixtures

        rows = [{"home_team": "Porto", "away_team": "Benfica", "league_id": 94}]
        result = match_betfair_to_fixtures(conn, rows)
        assert list(result.values()) == [1005]

    def test_row_factory_restored(self, conn):
        """conn.row_factory should be restored after the call."""
        from backend.services.betfair_client import match_betfair_to_fixtures

        conn.row_factory = None
        rows = [{"home_team": "Bayern Munich", "away_team": "Borussia Dortmund", "league_id": 78}]
        match_betfair_to_fixtures(conn, rows)
        assert conn.row_factory is None

    def test_missing_home_away_skipped(self, conn):
        from backend.services.betfair_client import match_betfair_to_fixtures

        rows = [{"home_team": None, "away_team": "Dortmund", "league_id": 78}]
        result = match_betfair_to_fixtures(conn, rows)
        assert len(result) == 0

    def test_no_league_id_returns_empty(self, conn):
        from backend.services.betfair_client import match_betfair_to_fixtures

        rows = [{"home_team": "Bayern Munich", "away_team": "Dortmund", "league_id": None}]
        result = match_betfair_to_fixtures(conn, rows)
        assert len(result) == 0


# ---------------------------------------------------------------------------
# persist_betfair_odds — row_factory safety
# ---------------------------------------------------------------------------

class TestPersistBetfairOdds:
    """Smoke test: persist_betfair_odds with empty input should not crash."""

    def test_empty_rows_returns_zeros(self):
        from backend.services.betfair_client import persist_betfair_odds

        conn = sqlite3.connect(":memory:")
        # Need fixtures_results table for match_betfair_to_fixtures
        conn.execute("""
            CREATE TABLE fixtures_results (
                fixture_id INTEGER PRIMARY KEY,
                home_team TEXT,
                away_team TEXT,
                league_id INTEGER,
                kickoff_utc TEXT,
                status TEXT
            )
        """)
        conn.commit()
        result = persist_betfair_odds(conn, [], "2026-04-07T12:00:00Z")
        assert result["betfair_rows_fetched"] == 0
        assert result["inserted"] == 0
