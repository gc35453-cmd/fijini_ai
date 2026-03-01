"""Tests for backend.services.fixture_statistics_service."""
import sqlite3
import sys
from pathlib import Path

import pytest

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.append(str(BASE_DIR))

from backend.services.fixture_statistics_service import (
    _parse_float,
    _parse_int,
    _parse_percentage,
    ensure_fixture_statistics_schema,
    get_fixture_ids_missing_statistics,
    ingest_statistics_for_fixture,
    load_statistics_for_fixtures,
    parse_api_team_statistics,
    upsert_fixture_statistics,
)


@pytest.fixture
def conn() -> sqlite3.Connection:
    c = sqlite3.connect(":memory:")
    ensure_fixture_statistics_schema(c)
    c.commit()
    return c


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------

class TestSchema:
    def test_table_created(self, conn: sqlite3.Connection) -> None:
        cursor = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='fixture_statistics'"
        )
        assert cursor.fetchone() is not None

    def test_idempotent(self, conn: sqlite3.Connection) -> None:
        ensure_fixture_statistics_schema(conn)
        ensure_fixture_statistics_schema(conn)


# ---------------------------------------------------------------------------
# Parsing helpers
# ---------------------------------------------------------------------------

class TestParsers:
    def test_parse_percentage_with_symbol(self) -> None:
        assert _parse_percentage("64%") == 64.0

    def test_parse_percentage_without_symbol(self) -> None:
        assert _parse_percentage("55.5") == 55.5

    def test_parse_percentage_none(self) -> None:
        assert _parse_percentage(None) is None

    def test_parse_percentage_null_string(self) -> None:
        assert _parse_percentage("null") is None

    def test_parse_int_valid(self) -> None:
        assert _parse_int(5) == 5
        assert _parse_int("3") == 3

    def test_parse_int_none(self) -> None:
        assert _parse_int(None) is None

    def test_parse_float_valid(self) -> None:
        assert _parse_float("1.5") == 1.5

    def test_parse_float_none(self) -> None:
        assert _parse_float(None) is None


# ---------------------------------------------------------------------------
# parse_api_team_statistics
# ---------------------------------------------------------------------------

class TestParseApiTeamStatistics:
    def test_full_response(self) -> None:
        block = {
            "team": {"id": 157, "name": "Bayern Munich"},
            "statistics": [
                {"type": "Shots on Goal", "value": 7},
                {"type": "Total Shots", "value": 15},
                {"type": "Ball Possession", "value": "64%"},
                {"type": "Corner Kicks", "value": 6},
                {"type": "Yellow Cards", "value": 2},
                {"type": "Red Cards", "value": 0},
                {"type": "expected_goals", "value": "2.10"},
                {"type": "Passes %", "value": "87%"},
            ],
        }
        result = parse_api_team_statistics(block)
        assert result["team_id"] == 157
        assert result["team_name"] == "Bayern Munich"
        assert result["shots_on_goal"] == 7
        assert result["total_shots"] == 15
        assert result["ball_possession"] == 64.0
        assert result["corner_kicks"] == 6
        assert result["yellow_cards"] == 2
        assert result["red_cards"] == 0
        assert result["expected_goals"] == 2.10
        assert result["pass_accuracy"] == 87.0

    def test_null_values_handled(self) -> None:
        block = {
            "team": {"id": 1, "name": "X"},
            "statistics": [
                {"type": "Shots on Goal", "value": None},
                {"type": "Total Shots", "value": None},
                {"type": "Ball Possession", "value": None},
            ],
        }
        result = parse_api_team_statistics(block)
        assert result["shots_on_goal"] is None
        assert result["total_shots"] is None
        assert result["ball_possession"] is None


# ---------------------------------------------------------------------------
# Upsert + idempotency
# ---------------------------------------------------------------------------

class TestUpsert:
    def test_insert_and_read(self, conn: sqlite3.Connection) -> None:
        stats = {
            "team_name": "TestTeam",
            "shots_on_goal": 5,
            "total_shots": 10,
            "ball_possession": 55.0,
            "corner_kicks": 3,
            "yellow_cards": 1,
            "red_cards": 0,
            "expected_goals": 1.5,
            "pass_accuracy": 80.0,
        }
        upsert_fixture_statistics(conn, fixture_id=100, team_id=1, stats=stats, ingested_at_utc="2026-01-01T00:00:00Z")
        conn.commit()

        rows = load_statistics_for_fixtures(conn, fixture_ids=[100])
        assert len(rows) == 1
        assert rows[0]["team_name"] == "TestTeam"
        assert rows[0]["shots_on_goal"] == 5

    def test_upsert_overwrites(self, conn: sqlite3.Connection) -> None:
        stats1 = {"team_name": "A", "shots_on_goal": 3}
        stats2 = {"team_name": "A", "shots_on_goal": 7}
        upsert_fixture_statistics(conn, fixture_id=100, team_id=1, stats=stats1, ingested_at_utc="2026-01-01T00:00:00Z")
        upsert_fixture_statistics(conn, fixture_id=100, team_id=1, stats=stats2, ingested_at_utc="2026-01-02T00:00:00Z")
        conn.commit()

        rows = load_statistics_for_fixtures(conn, fixture_ids=[100])
        assert len(rows) == 1
        assert rows[0]["shots_on_goal"] == 7


# ---------------------------------------------------------------------------
# ingest_statistics_for_fixture
# ---------------------------------------------------------------------------

class TestIngestStatisticsForFixture:
    def test_typical_response(self, conn: sqlite3.Connection) -> None:
        api_response = [
            {
                "team": {"id": 157, "name": "Bayern Munich"},
                "statistics": [
                    {"type": "Shots on Goal", "value": 7},
                    {"type": "Ball Possession", "value": "64%"},
                ],
            },
            {
                "team": {"id": 165, "name": "Borussia Dortmund"},
                "statistics": [
                    {"type": "Shots on Goal", "value": 3},
                    {"type": "Ball Possession", "value": "36%"},
                ],
            },
        ]
        count = ingest_statistics_for_fixture(
            conn, fixture_id=999, api_response=api_response,
            ingested_at_utc="2026-01-01T00:00:00Z",
        )
        conn.commit()
        assert count == 2

        rows = load_statistics_for_fixtures(conn, fixture_ids=[999])
        assert len(rows) == 2

    def test_empty_response(self, conn: sqlite3.Connection) -> None:
        count = ingest_statistics_for_fixture(conn, fixture_id=999, api_response=[])
        assert count == 0

    def test_missing_team_id_skipped(self, conn: sqlite3.Connection) -> None:
        api_response = [
            {"team": {"id": None, "name": "Unknown"}, "statistics": []},
        ]
        count = ingest_statistics_for_fixture(conn, fixture_id=999, api_response=api_response)
        assert count == 0


# ---------------------------------------------------------------------------
# get_fixture_ids_missing_statistics
# ---------------------------------------------------------------------------

class TestGetMissing:
    def test_all_missing(self, conn: sqlite3.Connection) -> None:
        missing = get_fixture_ids_missing_statistics(conn, [1, 2, 3])
        assert missing == [1, 2, 3]

    def test_some_present(self, conn: sqlite3.Connection) -> None:
        upsert_fixture_statistics(
            conn, fixture_id=1, team_id=10,
            stats={"team_name": "X"},
            ingested_at_utc="2026-01-01T00:00:00Z",
        )
        conn.commit()
        missing = get_fixture_ids_missing_statistics(conn, [1, 2, 3])
        assert missing == [2, 3]

    def test_empty_input(self, conn: sqlite3.Connection) -> None:
        assert get_fixture_ids_missing_statistics(conn, []) == []
