import sqlite3
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts.ingest_fixtures_results import (  # noqa: E402
    create_table_and_indexes,
    extract_fixture_rows,
    upsert_fixture_result,
)


def test_create_fixtures_results_table_schema_smoke():
    conn = sqlite3.connect(":memory:")
    create_table_and_indexes(conn)

    columns = conn.execute("PRAGMA table_info(fixtures_results)").fetchall()
    col_names = {row[1] for row in columns}
    assert col_names == {
        "fixture_id",
        "league_id",
        "season",
        "kickoff_utc",
        "home_team",
        "away_team",
        "home_team_logo",
        "away_team_logo",
        "status",
        "goals_home",
        "goals_away",
        "updated_at_utc",
        "referee_id",
        "referee_name",
    }

    fixture_id_col = next(row for row in columns if row[1] == "fixture_id")
    assert fixture_id_col[5] == 1  # pk

    indexes = conn.execute("PRAGMA index_list(fixtures_results)").fetchall()
    index_names = {row[1] for row in indexes}
    assert "idx_fixtures_results_fixture_id" in index_names
    assert "idx_fixtures_results_league_season" in index_names
    assert "idx_fixtures_results_kickoff_utc" in index_names


def test_upsert_fixtures_results_insert_then_update():
    conn = sqlite3.connect(":memory:")
    create_table_and_indexes(conn)

    row_insert = {
        "fixture_id": 9001,
        "league_id": 78,
        "season": 2025,
        "kickoff_utc": "2026-02-08T14:30:00+00:00",
        "home_team": "Bayern Munich",
        "away_team": "Dortmund",
        "status": "NS",
        "goals_home": None,
        "goals_away": None,
    }
    row_update = dict(row_insert)
    row_update["status"] = "1H"

    result_1 = upsert_fixture_result(
        conn=conn,
        row=row_insert,
        updated_at_utc="2026-02-08T08:00:00Z",
    )
    result_2 = upsert_fixture_result(
        conn=conn,
        row=row_update,
        updated_at_utc="2026-02-08T08:15:00Z",
    )

    assert result_1 == "inserted"
    assert result_2 == "updated"

    total = conn.execute("SELECT COUNT(*) FROM fixtures_results").fetchone()[0]
    assert total == 1

    stored = conn.execute(
        """
        SELECT status, updated_at_utc
        FROM fixtures_results
        WHERE fixture_id = 9001
        """
    ).fetchone()
    assert stored == ("1H", "2026-02-08T08:15:00Z")


def test_fixture_transition_ns_to_ft_sets_final_goals():
    conn = sqlite3.connect(":memory:")
    create_table_and_indexes(conn)

    payload_ns = {
        "response": [
            {
                "fixture": {
                    "id": 9100,
                    "date": "2026-02-08T18:30:00+00:00",
                    "status": {"short": "NS"},
                },
                "league": {"id": 78, "season": 2025},
                "teams": {
                    "home": {"name": "Leverkusen"},
                    "away": {"name": "Leipzig"},
                },
                "goals": {"home": None, "away": None},
            }
        ]
    }
    payload_ft = {
        "response": [
            {
                "fixture": {
                    "id": 9100,
                    "date": "2026-02-08T18:30:00+00:00",
                    "status": {"short": "FT"},
                },
                "league": {"id": 78, "season": 2025},
                "teams": {
                    "home": {"name": "Leverkusen"},
                    "away": {"name": "Leipzig"},
                },
                "goals": {"home": 2, "away": 1},
            }
        ]
    }

    ns_rows = extract_fixture_rows(payload_ns, fallback_league_id=78, fallback_season=2025)
    ft_rows = extract_fixture_rows(payload_ft, fallback_league_id=78, fallback_season=2025)

    assert ns_rows[0]["status"] == "NS"
    assert ns_rows[0]["goals_home"] is None
    assert ns_rows[0]["goals_away"] is None

    upsert_fixture_result(
        conn=conn,
        row=ns_rows[0],
        updated_at_utc="2026-02-08T09:00:00Z",
    )
    upsert_fixture_result(
        conn=conn,
        row=ft_rows[0],
        updated_at_utc="2026-02-08T21:00:00Z",
    )

    stored = conn.execute(
        """
        SELECT status, goals_home, goals_away
        FROM fixtures_results
        WHERE fixture_id = 9100
        """
    ).fetchone()
    assert stored == ("FT", 2, 1)

