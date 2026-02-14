import sqlite3
import sys
from pathlib import Path

import pytest

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.append(str(BASE_DIR))

from backend.ml.b2.constants import FEATURE_NAMES
from backend.ml.b2.dataset import build_b2_feature_dataset


def _create_schema(conn: sqlite3.Connection) -> None:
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


def _insert_fixture(
    conn: sqlite3.Connection,
    *,
    fixture_id: int,
    kickoff_utc: str | None,
    home_team: str,
    away_team: str,
    status: str,
    goals_home: int | None,
    goals_away: int | None,
    league_id: int = 78,
    season: int = 2025,
) -> None:
    conn.execute(
        """
        INSERT INTO fixtures_results (
            fixture_id,
            league_id,
            season,
            kickoff_utc,
            home_team,
            away_team,
            status,
            goals_home,
            goals_away
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            int(fixture_id),
            int(league_id),
            int(season),
            kickoff_utc,
            home_team,
            away_team,
            status,
            goals_home,
            goals_away,
        ),
    )


def test_kickoff_parsing_exclusions_and_stable_ordering() -> None:
    conn = sqlite3.connect(":memory:")
    _create_schema(conn)

    _insert_fixture(
        conn,
        fixture_id=1001,
        kickoff_utc="2026-01-01T12:00:00Z",
        home_team="Team A",
        away_team="Team B",
        status="FT",
        goals_home=1,
        goals_away=0,
    )
    _insert_fixture(
        conn,
        fixture_id=1000,
        kickoff_utc="2026-01-01T15:00:00+03:00",
        home_team="Team C",
        away_team="Team D",
        status="FT",
        goals_home=0,
        goals_away=0,
    )
    _insert_fixture(
        conn,
        fixture_id=1002,
        kickoff_utc=None,
        home_team="Team E",
        away_team="Team F",
        status="FT",
        goals_home=2,
        goals_away=1,
    )
    _insert_fixture(
        conn,
        fixture_id=1003,
        kickoff_utc="not-a-date",
        home_team="Team G",
        away_team="Team H",
        status="FT",
        goals_home=2,
        goals_away=2,
    )
    _insert_fixture(
        conn,
        fixture_id=1004,
        kickoff_utc="2026-01-01T18:00:00Z",
        home_team="Team I",
        away_team="Team J",
        status="NS",
        goals_home=None,
        goals_away=None,
    )
    conn.commit()

    dataset = build_b2_feature_dataset(conn, last_n=10)
    rows = dataset["rows"]

    assert dataset["total_candidate_rows"] == 4
    assert dataset["excluded_kickoff_null_count"] == 1
    assert dataset["excluded_kickoff_unparsable_count"] == 1
    assert dataset["used_rows"] == 2
    assert [row["fixture_id"] for row in rows] == [1000, 1001]
    assert rows[0]["kickoff_utc"] == "2026-01-01T12:00:00Z"
    assert rows[1]["kickoff_utc"] == "2026-01-01T12:00:00Z"


def test_features_and_labels_are_deterministic_with_last_n_window() -> None:
    conn = sqlite3.connect(":memory:")
    _create_schema(conn)

    _insert_fixture(
        conn,
        fixture_id=2001,
        kickoff_utc="2026-01-01T12:00:00Z",
        home_team=" Team A ",
        away_team="Team B",
        status="FT",
        goals_home=2,
        goals_away=0,
    )
    _insert_fixture(
        conn,
        fixture_id=2002,
        kickoff_utc="2026-01-05T12:00:00Z",
        home_team="Team C",
        away_team="Team A",
        status="FT",
        goals_home=1,
        goals_away=1,
    )
    _insert_fixture(
        conn,
        fixture_id=2003,
        kickoff_utc="2026-01-10T12:00:00Z",
        home_team="Team A",
        away_team="Team D",
        status="FT",
        goals_home=0,
        goals_away=3,
    )
    conn.commit()

    dataset_a = build_b2_feature_dataset(conn, last_n=10)
    dataset_b = build_b2_feature_dataset(conn, last_n=10)

    assert dataset_a["feature_names"] == FEATURE_NAMES
    assert dataset_a["rows"] == dataset_b["rows"]

    row_2003 = next(row for row in dataset_a["rows"] if row["fixture_id"] == 2003)
    assert row_2003["label_market_1"] == "away"
    assert row_2003["label_market_5"] == "over"
    assert row_2003["label_market_8"] == "no"
    assert row_2003["home_points_per_game_last_n"] == pytest.approx(2.0)
    assert row_2003["home_win_rate_last_n"] == pytest.approx(0.5)
    assert row_2003["home_draw_rate_last_n"] == pytest.approx(0.5)
    assert row_2003["home_loss_rate_last_n"] == pytest.approx(0.0)
    assert row_2003["home_goal_diff_last_n"] == pytest.approx(1.0)
    assert row_2003["away_points_per_game_last_n"] == pytest.approx(0.0)
