import sqlite3
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts.ingest_bundesliga_prematch_odds import (
    _extract_bookmaker_rows_for_bet,
    create_table_and_indexes,
    extract_fixture_ids,
    upsert_odds_row,
)


def test_extract_fixture_ids_dedupes_and_sorts():
    payload = {
        "response": [
            {"fixture": {"id": 2002}},
            {"fixture": {"id": 1001}},
            {"fixture": {"id": "1001"}},
            {"fixture": {"id": None}},
            {"fixture": {}},
        ]
    }

    assert extract_fixture_ids(payload) == [1001, 2002]


def test_extract_rows_for_ou_keeps_only_bookmakers_11_4_and_ou_25():
    payload = {
        "response": [
            {
                "fixture": {"id": 3001},
                "league": {"id": 78, "season": 2025},
                "bookmakers": [
                    {
                        "id": 11,
                        "name": "1xBet",
                        "bets": [
                            {
                                "id": 5,
                                "name": "Goals Over/Under",
                                "values": [
                                    {"value": "Over 2.5", "odd": "1.91"},
                                    {"value": "Under 2.5", "odd": "1.98"},
                                    {"value": "Over 3.5", "odd": "2.80"},
                                ],
                            }
                        ],
                    },
                    {
                        "id": 4,
                        "name": "Pinnacle",
                        "bets": [
                            {
                                "id": 5,
                                "name": "Goals Over/Under",
                                "values": [
                                    {"value": "Over 2.5", "odd": "2.01"},
                                    {"value": "Under 2.5", "odd": "1.82"},
                                ],
                            }
                        ],
                    },
                    {
                        "id": 99,
                        "name": "OtherBookmaker",
                        "bets": [
                            {
                                "id": 5,
                                "name": "Goals Over/Under",
                                "values": [
                                    {"value": "Over 2.5", "odd": "1.70"},
                                ],
                            }
                        ],
                    },
                ],
            }
        ]
    }

    rows = _extract_bookmaker_rows_for_bet(
        odds_payload=payload,
        fallback_fixture_id=3001,
        fallback_league_id=78,
        fallback_season=2025,
        target_bet_id=5,
        allowed_values={"Over 2.5", "Under 2.5"},
        allowed_bookmakers={11, 4},
    )

    assert len(rows) == 4
    assert {r["bookmaker_id"] for r in rows} == {11, 4}
    assert {r["value"] for r in rows} == {"Over 2.5", "Under 2.5"}
    assert {r["bet_id"] for r in rows} == {5}


def test_extract_rows_for_btts_keeps_only_yes_no_with_valid_odd():
    payload = {
        "response": [
            {
                "fixture": {"id": 3002},
                "league": {"id": 78, "season": 2025},
                "bookmakers": [
                    {
                        "id": 11,
                        "name": "1xBet",
                        "bets": [
                            {
                                "id": 8,
                                "name": "Both Teams Score",
                                "values": [
                                    {"value": "Yes", "odd": "1.77"},
                                    {"value": "No", "odd": "2.09"},
                                    {"value": "Maybe", "odd": "10.0"},
                                ],
                            }
                        ],
                    },
                    {
                        "id": 4,
                        "name": "Pinnacle",
                        "bets": [
                            {
                                "id": 8,
                                "name": "Both Teams Score",
                                "values": [
                                    {"value": "Yes", "odd": "1.81"},
                                    {"value": "No", "odd": None},
                                ],
                            }
                        ],
                    },
                ],
            }
        ]
    }

    rows = _extract_bookmaker_rows_for_bet(
        odds_payload=payload,
        fallback_fixture_id=3002,
        fallback_league_id=78,
        fallback_season=2025,
        target_bet_id=8,
        allowed_values={"Yes", "No"},
        allowed_bookmakers={11, 4},
    )

    assert len(rows) == 3
    assert {r["bookmaker_id"] for r in rows} == {11, 4}
    assert {r["value"] for r in rows} == {"Yes", "No"}
    assert all(isinstance(r["odd"], float) for r in rows)


def test_upsert_updates_existing_row_without_duplicate():
    conn = sqlite3.connect(":memory:")
    create_table_and_indexes(conn)

    first_row = {
        "fixture_id": 4444,
        "league_id": 78,
        "season": 2025,
        "bookmaker_id": 11,
        "bookmaker_name": "1xBet",
        "bet_id": 8,
        "bet_name": "Both Teams Score",
        "value": "Yes",
        "odd": 1.82,
    }
    second_row = dict(first_row)
    second_row["odd"] = 1.74
    second_row["bookmaker_name"] = "1xBet Updated"

    result_1 = upsert_odds_row(
        conn=conn,
        snapshot_date="2026-02-07",
        fetched_at_utc="2026-02-07T10:00:00Z",
        row=first_row,
    )
    result_2 = upsert_odds_row(
        conn=conn,
        snapshot_date="2026-02-07",
        fetched_at_utc="2026-02-07T11:00:00Z",
        row=second_row,
    )

    assert result_1 == "inserted"
    assert result_2 == "updated"

    total = conn.execute("SELECT COUNT(*) FROM odds_prematch").fetchone()[0]
    assert total == 1

    record = conn.execute(
        """
        SELECT odd, bookmaker_name, fetched_at_utc
        FROM odds_prematch
        WHERE snapshot_date = '2026-02-07'
          AND fixture_id = 4444
          AND bookmaker_id = 11
          AND bet_id = 8
          AND value = 'Yes'
        """
    ).fetchone()
    assert record == (1.74, "1xBet Updated", "2026-02-07T11:00:00Z")
