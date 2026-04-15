"""Tests for backend.ml.b3.dataset — feature names, determinism, runtime parity."""
import sqlite3
import sys
from pathlib import Path

import pytest

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.append(str(BASE_DIR))

from backend.ml.b3.constants import FEATURE_NAMES
from backend.ml.b3.dataset import build_b3_feature_dataset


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
    status: str = "FT",
    goals_home: int | None = 1,
    goals_away: int | None = 0,
    league_id: int = 78,
    season: int = 2025,
) -> None:
    conn.execute(
        """
        INSERT INTO fixtures_results (
            fixture_id, league_id, season, kickoff_utc,
            home_team, away_team, status, goals_home, goals_away
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (fixture_id, league_id, season, kickoff_utc,
         home_team, away_team, status, goals_home, goals_away),
    )


def test_feature_names_are_unique() -> None:
    assert len(FEATURE_NAMES) == len(set(FEATURE_NAMES))


def test_feature_names_count() -> None:
    # 143 features: 102 base + 6 corner/card + 4 corner/card diffs + 8 H2H + 11 league one-hot + 4 league-normalized goals + 2 referee + 2 congestion + 4 ELO
    assert len(FEATURE_NAMES) == 143


def test_empty_database_returns_empty_rows() -> None:
    conn = sqlite3.connect(":memory:")
    _create_schema(conn)
    result = build_b3_feature_dataset(conn)
    assert result["rows"] == []
    assert result["used_rows"] == 0


def test_kickoff_null_excluded() -> None:
    conn = sqlite3.connect(":memory:")
    _create_schema(conn)
    _insert_fixture(conn, fixture_id=1, kickoff_utc=None, home_team="A", away_team="B", status="FT")
    _insert_fixture(conn, fixture_id=2, kickoff_utc="2026-01-02T15:00:00Z", home_team="A", away_team="B", status="FT")
    result = build_b3_feature_dataset(conn)
    assert result["excluded_kickoff_null_count"] == 1
    assert result["used_rows"] == 1


def test_all_contractual_features_present_in_rows() -> None:
    conn = sqlite3.connect(":memory:")
    _create_schema(conn)
    for i in range(5):
        _insert_fixture(
            conn,
            fixture_id=1000 + i,
            kickoff_utc=f"2026-01-{10 + i:02d}T15:00:00Z",
            home_team="Bayern Munich",
            away_team="Borussia Dortmund",
            goals_home=(i % 3),
            goals_away=((i + 1) % 3),
        )
    result = build_b3_feature_dataset(conn)
    assert result["used_rows"] == 5

    for row in result["rows"]:
        for feature_name in FEATURE_NAMES:
            assert feature_name in row, f"Missing feature: {feature_name}"
            assert isinstance(row[feature_name], float), f"{feature_name} is not float"


def test_labels_present_in_rows() -> None:
    conn = sqlite3.connect(":memory:")
    _create_schema(conn)
    _insert_fixture(
        conn, fixture_id=1, kickoff_utc="2026-01-01T15:00:00Z",
        home_team="A", away_team="B", goals_home=2, goals_away=1,
    )
    result = build_b3_feature_dataset(conn)
    row = result["rows"][0]
    assert row["label_market_1"] == "home"
    assert row["label_market_5"] == "over"   # 2+1=3 >= 3
    assert row["label_market_8"] == "yes"    # both scored


def test_deterministic_output() -> None:
    """Two builds on the same data produce identical feature rows."""
    conn = sqlite3.connect(":memory:")
    _create_schema(conn)
    for i in range(10):
        _insert_fixture(
            conn,
            fixture_id=1000 + i,
            kickoff_utc=f"2026-01-{10 + i:02d}T15:00:00Z",
            home_team="Team A",
            away_team="Team B",
            goals_home=i % 3,
            goals_away=(i + 1) % 2,
        )
    result1 = build_b3_feature_dataset(conn)
    result2 = build_b3_feature_dataset(conn)
    assert len(result1["rows"]) == len(result2["rows"])
    for r1, r2 in zip(result1["rows"], result2["rows"]):
        for feature_name in FEATURE_NAMES:
            assert r1[feature_name] == r2[feature_name], f"Non-deterministic: {feature_name}"


def test_league_filter() -> None:
    conn = sqlite3.connect(":memory:")
    _create_schema(conn)
    _insert_fixture(
        conn, fixture_id=1, kickoff_utc="2026-01-01T15:00:00Z",
        home_team="A", away_team="B", league_id=78,
    )
    _insert_fixture(
        conn, fixture_id=2, kickoff_utc="2026-01-02T15:00:00Z",
        home_team="C", away_team="D", league_id=39,
    )
    result = build_b3_feature_dataset(conn, league_id=78)
    assert result["used_rows"] == 1
    assert result["rows"][0]["fixture_id"] == 1


def test_with_fixture_statistics_lookup() -> None:
    """When stats_lookup is provided, feature building still works."""
    conn = sqlite3.connect(":memory:")
    _create_schema(conn)
    for i in range(3):
        _insert_fixture(
            conn,
            fixture_id=1000 + i,
            kickoff_utc=f"2026-01-{10 + i:02d}T15:00:00Z",
            home_team="Bayern Munich",
            away_team="Dortmund",
            goals_home=1,
            goals_away=0,
        )

    stats_lookup = {
        (1000, "bayern munich"): {
            "shots_on_goal": 5, "total_shots": 12, "ball_possession": 60.0,
            "corner_kicks": 4, "yellow_cards": 1, "expected_goals": 1.5, "pass_accuracy": 85.0,
        },
        (1000, "dortmund"): {
            "shots_on_goal": 3, "total_shots": 8, "ball_possession": 40.0,
            "corner_kicks": 2, "yellow_cards": 2, "expected_goals": 0.8, "pass_accuracy": 78.0,
        },
    }
    result = build_b3_feature_dataset(conn, stats_lookup=stats_lookup)
    assert result["used_rows"] == 3
