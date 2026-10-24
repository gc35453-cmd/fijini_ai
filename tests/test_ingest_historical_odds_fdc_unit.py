"""Unit tests for scripts/ingest_historical_odds_fdc.py."""
from __future__ import annotations

import sqlite3
import textwrap
from unittest.mock import patch

import pytest

from scripts.ingest_historical_odds_fdc import (
    SOURCE_CLOSING,
    SOURCE_OPENING,
    _match_team_name,
    _normalize_team_name,
    _parse_csv_date,
    _safe_float,
    build_odds_rows,
    ingest_league_season,
    match_fixture,
    parse_csv_rows,
)


# ---------------------------------------------------------------------------
# _normalize_team_name
# ---------------------------------------------------------------------------


class TestNormalizeTeamName:
    def test_basic(self):
        assert _normalize_team_name("Arsenal") == "arsenal"

    def test_strip_fc_prefix(self):
        assert _normalize_team_name("FC Augsburg") == "augsburg"

    def test_strip_sc_prefix(self):
        assert _normalize_team_name("SC Freiburg") == "freiburg"

    def test_strip_vfl_prefix(self):
        assert _normalize_team_name("VfL Bochum") == "bochum"

    def test_strip_1fc_prefix(self):
        assert _normalize_team_name("1. FC Köln") == "koln"

    def test_umlaut_replacement(self):
        assert _normalize_team_name("Bayern München") == "bayern munchen"

    def test_munich_munchen_normalization(self):
        """Both 'Munich' and 'München' normalize to the same form."""
        assert _normalize_team_name("Bayern Munich") == _normalize_team_name("Bayern München")

    def test_apostrophe_removal(self):
        assert _normalize_team_name("Nott'm Forest") == "nottm forest"


# ---------------------------------------------------------------------------
# _match_team_name
# ---------------------------------------------------------------------------


class TestMatchTeamName:
    @pytest.fixture()
    def db_teams(self):
        """Simulated normalized DB team names → originals."""
        teams = [
            "Manchester United",
            "Manchester City",
            "Arsenal",
            "Nottingham Forest",
            "Eintracht Frankfurt",
            "Bayer Leverkusen",
            "Borussia Monchengladbach",
            "Athletic Club",
            "Atletico Madrid",
            "Real Betis",
            "AC Milan",
            "Hellas Verona",
            "NEC Nijmegen",
            "Fortuna Sittard",
            "PEC Zwolle",
        ]
        return {_normalize_team_name(t): t for t in teams}

    def test_direct_mapping_man_united(self, db_teams):
        assert _match_team_name("Man United", db_teams) == "Manchester United"

    def test_direct_mapping_man_city(self, db_teams):
        assert _match_team_name("Man City", db_teams) == "Manchester City"

    def test_direct_mapping_nottm_forest(self, db_teams):
        assert _match_team_name("Nott'm Forest", db_teams) == "Nottingham Forest"

    def test_direct_mapping_ein_frankfurt(self, db_teams):
        assert _match_team_name("Ein Frankfurt", db_teams) == "Eintracht Frankfurt"

    def test_direct_mapping_leverkusen(self, db_teams):
        assert _match_team_name("Leverkusen", db_teams) == "Bayer Leverkusen"

    def test_direct_mapping_mgladbach(self, db_teams):
        assert _match_team_name("M'gladbach", db_teams) == "Borussia Monchengladbach"

    def test_direct_mapping_ath_bilbao(self, db_teams):
        assert _match_team_name("Ath Bilbao", db_teams) == "Athletic Club"

    def test_direct_mapping_ath_madrid(self, db_teams):
        assert _match_team_name("Ath Madrid", db_teams) == "Atletico Madrid"

    def test_direct_mapping_betis(self, db_teams):
        assert _match_team_name("Betis", db_teams) == "Real Betis"

    def test_direct_mapping_milan(self, db_teams):
        assert _match_team_name("Milan", db_teams) == "AC Milan"

    def test_direct_mapping_verona(self, db_teams):
        assert _match_team_name("Verona", db_teams) == "Hellas Verona"

    def test_direct_mapping_nijmegen(self, db_teams):
        assert _match_team_name("Nijmegen", db_teams) == "NEC Nijmegen"

    def test_direct_mapping_for_sittard(self, db_teams):
        assert _match_team_name("For Sittard", db_teams) == "Fortuna Sittard"

    def test_direct_mapping_zwolle(self, db_teams):
        assert _match_team_name("Zwolle", db_teams) == "PEC Zwolle"

    def test_exact_match(self, db_teams):
        assert _match_team_name("Arsenal", db_teams) == "Arsenal"

    def test_no_match_returns_none(self, db_teams):
        assert _match_team_name("Imaginary FC", db_teams) is None


# ---------------------------------------------------------------------------
# _parse_csv_date
# ---------------------------------------------------------------------------


class TestParseCsvDate:
    def test_ddmmyyyy(self):
        assert _parse_csv_date("16/08/2024") == "2024-08-16"

    def test_ddmmyy(self):
        assert _parse_csv_date("16/08/24") == "2024-08-16"

    def test_invalid(self):
        assert _parse_csv_date("not-a-date") is None


# ---------------------------------------------------------------------------
# _safe_float
# ---------------------------------------------------------------------------


class TestSafeFloat:
    def test_valid(self):
        assert _safe_float("1.65") == 1.65

    def test_empty_string(self):
        assert _safe_float("") is None

    def test_none(self):
        assert _safe_float(None) is None

    def test_invalid(self):
        assert _safe_float("N/A") is None


# ---------------------------------------------------------------------------
# parse_csv_rows
# ---------------------------------------------------------------------------


class TestParseCsvRows:
    def test_basic_parsing(self):
        csv_text = textwrap.dedent("""\
            Div,Date,HomeTeam,AwayTeam,FTHG,FTAG,PSH,PSD,PSA
            E0,16/08/2024,Man United,Fulham,1,0,1.63,4.38,5.30
            E0,17/08/2024,Arsenal,Wolves,2,0,1.25,6.50,12.00
        """)
        rows = parse_csv_rows(csv_text)
        assert len(rows) == 2
        assert rows[0]["HomeTeam"] == "Man United"
        assert rows[1]["AwayTeam"] == "Wolves"

    def test_skip_empty_rows(self):
        csv_text = "Div,Date,HomeTeam,AwayTeam\n,,,,\n"
        rows = parse_csv_rows(csv_text)
        assert len(rows) == 0


# ---------------------------------------------------------------------------
# build_odds_rows
# ---------------------------------------------------------------------------


class TestBuildOddsRows:
    def test_full_row(self):
        csv_row = {
            "HomeTeam": "Arsenal",
            "AwayTeam": "Wolves",
            "Date": "17/08/2024",
            "PSH": "1.25",
            "PSD": "6.50",
            "PSA": "12.00",
            "PSCH": "1.30",
            "PSCD": "6.00",
            "PSCA": "10.00",
            "P>2.5": "1.80",
            "P<2.5": "2.10",
            "PC>2.5": "1.85",
            "PC<2.5": "2.05",
            "AHh": "-2",
            "PAHH": "1.88",
            "PAHA": "2.00",
            "AHCh": "-2.25",
            "PCAHH": "2.02",
            "PCAHA": "1.91",
        }
        opening, closing = build_odds_rows(csv_row, fixture_id=12345)

        # 3 opening 1X2 + 2 opening O/U + 2 opening AH = 7
        assert len(opening) == 7
        # 3 closing 1X2 + 2 closing O/U + 2 closing AH = 7
        assert len(closing) == 7

        # Check market 1 opening.
        m1_opening = [r for r in opening if r["market_id"] == 1]
        assert len(m1_opening) == 3
        home_row = next(r for r in m1_opening if r["selection_key"] == "home")
        assert home_row["odds"] == 1.25
        assert home_row["source"] == SOURCE_OPENING

        # Check market 5 closing.
        m5_closing = [r for r in closing if r["market_id"] == 5]
        assert len(m5_closing) == 2
        over_row = next(r for r in m5_closing if r["selection_key"] == "over")
        assert over_row["odds"] == 1.85
        assert over_row["line"] == 2.5
        assert over_row["source"] == SOURCE_CLOSING

        # Check market 31 opening.
        m31_opening = [r for r in opening if r["market_id"] == 31]
        assert len(m31_opening) == 2
        ah_home = next(r for r in m31_opening if r["selection_key"] == "home")
        assert ah_home["odds"] == 1.88
        assert ah_home["line"] == -2.0
        assert "Home -2" in ah_home["provider_selection"]

        # Check market 31 closing.
        m31_closing = [r for r in closing if r["market_id"] == 31]
        assert len(m31_closing) == 2
        ah_away_close = next(r for r in m31_closing if r["selection_key"] == "away")
        assert ah_away_close["odds"] == 1.91
        assert ah_away_close["line"] == -2.25

    def test_missing_pinnacle_odds(self):
        csv_row = {
            "HomeTeam": "Arsenal",
            "AwayTeam": "Wolves",
            "Date": "17/08/2024",
            "PSH": "",
            "PSD": "",
            "PSA": "",
        }
        opening, closing = build_odds_rows(csv_row, fixture_id=12345)
        assert len(opening) == 0
        assert len(closing) == 0


# ---------------------------------------------------------------------------
# match_fixture
# ---------------------------------------------------------------------------


class TestMatchFixture:
    def test_exact_match(self):
        db_teams = {
            _normalize_team_name("Arsenal"): "Arsenal",
            _normalize_team_name("Wolves"): "Wolves",
        }
        fixtures_by_date = {
            "2024-08-17": [
                {"fixture_id": 100, "home_team": "Arsenal", "away_team": "Wolves", "kickoff_utc": "2024-08-17T15:00:00Z"},
            ]
        }
        csv_row = {"Date": "17/08/2024", "HomeTeam": "Arsenal", "AwayTeam": "Wolves"}
        result = match_fixture(csv_row, fixtures_by_date, db_teams)
        assert result is not None
        assert result["fixture_id"] == 100

    def test_timezone_shift_match(self):
        """Match should work when DB date is ±1 day from CSV date."""
        db_teams = {
            _normalize_team_name("Arsenal"): "Arsenal",
            _normalize_team_name("Wolves"): "Wolves",
        }
        # Fixture is on the 18th in UTC, but CSV shows 17th (local time).
        fixtures_by_date = {
            "2024-08-18": [
                {"fixture_id": 100, "home_team": "Arsenal", "away_team": "Wolves", "kickoff_utc": "2024-08-18T00:30:00Z"},
            ]
        }
        csv_row = {"Date": "17/08/2024", "HomeTeam": "Arsenal", "AwayTeam": "Wolves"}
        result = match_fixture(csv_row, fixtures_by_date, db_teams)
        assert result is not None
        assert result["fixture_id"] == 100

    def test_no_match(self):
        db_teams = {_normalize_team_name("Arsenal"): "Arsenal"}
        fixtures_by_date = {}
        csv_row = {"Date": "17/08/2024", "HomeTeam": "Arsenal", "AwayTeam": "Unknown FC"}
        result = match_fixture(csv_row, fixtures_by_date, db_teams)
        assert result is None


# ---------------------------------------------------------------------------
# ingest_league_season (integration with mock download)
# ---------------------------------------------------------------------------


class TestIngestLeagueSeason:
    @pytest.fixture()
    def db_conn(self, tmp_path):
        """Create an in-memory DB with fixtures_results and odds_snapshots."""
        db_path = tmp_path / "test.db"
        conn = sqlite3.connect(str(db_path))
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("""
            CREATE TABLE fixtures_results (
                fixture_id INTEGER PRIMARY KEY,
                league_id INTEGER NOT NULL,
                season INTEGER NOT NULL,
                kickoff_utc TEXT NOT NULL,
                home_team TEXT NOT NULL,
                away_team TEXT NOT NULL,
                status TEXT NOT NULL,
                goals_home INTEGER,
                goals_away INTEGER,
                updated_at_utc TEXT NOT NULL
            )
        """)
        conn.execute("""
            INSERT INTO fixtures_results VALUES
            (1001, 39, 2024, '2024-08-16T20:00:00Z', 'Manchester United', 'Fulham', 'FT', 1, 0, '2024-08-16T22:00:00Z'),
            (1002, 39, 2024, '2024-08-17T15:00:00Z', 'Arsenal', 'Wolves', 'FT', 2, 0, '2024-08-17T17:00:00Z')
        """)
        conn.commit()
        yield conn
        conn.close()

    def test_dry_run(self, db_conn):
        csv_text = textwrap.dedent("""\
            Div,Date,Time,HomeTeam,AwayTeam,FTHG,FTAG,FTR,PSH,PSD,PSA,PSCH,PSCD,PSCA,P>2.5,P<2.5,PC>2.5,PC<2.5
            E0,16/08/2024,20:00,Man United,Fulham,1,0,H,1.63,4.38,5.30,1.65,4.23,5.28,1.56,2.56,1.63,2.38
            E0,17/08/2024,15:00,Arsenal,Wolves,2,0,H,1.25,6.50,12.00,1.22,7.00,13.00,1.80,2.10,1.85,2.05
        """)
        with patch("scripts.ingest_historical_odds_fdc.download_csv", return_value=csv_text):
            stats = ingest_league_season(db_conn, league_id=39, season=2024, dry_run=True)

        assert stats["csv_rows"] == 2
        assert stats["matched"] == 2
        assert stats["unmatched"] == 0
        # Dry run — no DB writes.
        assert stats["opening_inserted"] == 0
        assert stats["closing_inserted"] == 0

    def test_actual_insert(self, db_conn):
        csv_text = textwrap.dedent("""\
            Div,Date,Time,HomeTeam,AwayTeam,FTHG,FTAG,FTR,PSH,PSD,PSA,PSCH,PSCD,PSCA,P>2.5,P<2.5,PC>2.5,PC<2.5
            E0,16/08/2024,20:00,Man United,Fulham,1,0,H,1.63,4.38,5.30,1.65,4.23,5.28,1.56,2.56,1.63,2.38
        """)
        with patch("scripts.ingest_historical_odds_fdc.download_csv", return_value=csv_text):
            stats = ingest_league_season(db_conn, league_id=39, season=2024, dry_run=False)

        assert stats["matched"] == 1
        assert stats["opening_inserted"] > 0

        # Verify rows in DB.
        rows = db_conn.execute(
            "SELECT COUNT(*) FROM odds_snapshots WHERE source = ?",
            (SOURCE_OPENING,),
        ).fetchone()[0]
        assert rows == 5  # 3 (1X2) + 2 (O/U 2.5)

        closing_rows = db_conn.execute(
            "SELECT COUNT(*) FROM odds_snapshots WHERE source = ?",
            (SOURCE_CLOSING,),
        ).fetchone()[0]
        assert closing_rows == 5

    def test_idempotent_reinsert(self, db_conn):
        """Running ingestion twice should not duplicate rows."""
        csv_text = textwrap.dedent("""\
            Div,Date,Time,HomeTeam,AwayTeam,FTHG,FTAG,FTR,PSH,PSD,PSA,P>2.5,P<2.5
            E0,16/08/2024,20:00,Man United,Fulham,1,0,H,1.63,4.38,5.30,1.56,2.56
        """)
        with patch("scripts.ingest_historical_odds_fdc.download_csv", return_value=csv_text):
            ingest_league_season(db_conn, league_id=39, season=2024, dry_run=False)
            ingest_league_season(db_conn, league_id=39, season=2024, dry_run=False)

        rows = db_conn.execute(
            "SELECT COUNT(*) FROM odds_snapshots WHERE source = ?",
            (SOURCE_OPENING,),
        ).fetchone()[0]
        assert rows == 5  # Not 10.
