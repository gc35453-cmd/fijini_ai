import sqlite3
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.services.odds_snapshots_service import (  # noqa: E402
    canonicalize_provider_selection,
    ensure_odds_snapshots_schema,
    normalize_odds_payload,
    persist_odds_snapshots,
    sync_odds_for_fixture_ids,
)


def test_canonicalize_provider_selection_collapses_whitespace():
    assert canonicalize_provider_selection("  Over   9.5\tCorners  ") == "Over 9.5 Corners"


def test_normalize_odds_payload_maps_supported_bet_ids_and_keeps_only_ou_25():
    payload = {
        "response": [
            {
                "fixture": {"id": 1001},
                "bookmakers": [
                    {
                        "id": 11,
                        "name": "1xBet",
                        "bets": [
                            {
                                "id": 1,
                                "name": "Variable Name 1X2",
                                "values": [
                                    {"value": " Bayern   Munich ", "odd": "1.95"},
                                    {"value": "X", "odd": "3.40"},
                                    {"value": "Borussia Dortmund", "odd": "4.10"},
                                ],
                            },
                            {
                                "id": 5,
                                "name": "Any O/U Name",
                                "values": [
                                    {"value": "Over 2.5", "odd": "1.85"},
                                    {"value": "Under 2.5", "odd": "2.01"},
                                    {"value": "Over 3.5", "odd": "2.80"},
                                ],
                            },
                            {
                                "id": 8,
                                "name": "Any BTTS Name",
                                "values": [
                                    {"value": " Yes ", "odd": "1.77"},
                                    {"value": "No", "odd": "2.08"},
                                ],
                            },
                            {
                                "id": 45,
                                "name": "Any Corners Name",
                                "values": [
                                    {"value": "Over   9.5", "odd": "1.90"},
                                    {"value": "Under 9.5", "odd": "1.92"},
                                ],
                            },
                            {
                                "id": 80,
                                "name": "Any Cards Name",
                                "values": [
                                    {"value": "Over 4.5", "odd": "1.70"},
                                    {"value": "Under 4.5", "odd": "2.20"},
                                ],
                            },
                            {
                                "id": 999,
                                "name": "Unsupported",
                                "values": [
                                    {"value": "Over 1.5", "odd": "1.10"},
                                ],
                            },
                        ],
                    }
                ],
            }
        ]
    }

    rows = normalize_odds_payload(
        fixture_id=1001,
        payload=payload,
        source="api_football",
        home_team="Bayern Munich",
        away_team="Borussia Dortmund",
    )

    assert len(rows) == 11
    by_market = {}
    for row in rows:
        by_market.setdefault(int(row["market_id"]), []).append(row)
        assert row["source"] == "api_football"
        assert "  " not in str(row["provider_selection"])

    assert set(by_market.keys()) == {1, 5, 8, 45, 80}
    assert {row["selection_key"] for row in by_market[1]} == {"home", "draw", "away"}
    assert {row["line"] for row in by_market[5]} == {2.5}
    assert {row["selection_key"] for row in by_market[5]} == {"over", "under"}
    assert {row["selection_key"] for row in by_market[8]} == {"yes", "no"}
    assert {row["line"] for row in by_market[45]} == {9.5}
    assert {row["line"] for row in by_market[80]} == {4.5}


def test_normalize_odds_payload_1x2_uses_unmapped_fallback():
    payload = {
        "response": [
            {
                "fixture": {"id": 2001},
                "bookmakers": [
                    {
                        "id": 11,
                        "name": "1xBet",
                        "bets": [
                            {
                                "id": 1,
                                "name": "Match Winner",
                                "values": [
                                    {"value": "  Unknown Team  ", "odd": "2.10"},
                                ],
                            }
                        ],
                    }
                ],
            }
        ]
    }

    rows = normalize_odds_payload(
        fixture_id=2001,
        payload=payload,
        source="api_football",
        home_team="Team A",
        away_team="Team B",
    )
    assert len(rows) == 1
    assert rows[0]["selection_key"] == "unmapped"
    assert rows[0]["provider_selection"] == "Unknown Team"


def test_normalize_odds_payload_applies_allowed_bookmaker_and_market_filters_without_error():
    payload = {
        "response": [
            {
                "fixture": {"id": 2101},
                "bookmakers": [
                    {
                        "id": 11,
                        "name": "1xBet",
                        "bets": [
                            {
                                "id": 8,
                                "name": "BTTS",
                                "values": [
                                    {"value": "Yes", "odd": "1.77"},
                                    {"value": "No", "odd": "2.08"},
                                ],
                            },
                            {
                                "id": 80,
                                "name": "Cards O/U",
                                "values": [
                                    {"value": "Over 4.5", "odd": "1.70"},
                                    {"value": "Under 4.5", "odd": "2.20"},
                                ],
                            },
                        ],
                    },
                    {
                        "id": 4,
                        "name": "Pinnacle",
                        "bets": [
                            {
                                "id": 8,
                                "name": "BTTS",
                                "values": [
                                    {"value": "Yes", "odd": "1.70"},
                                    {"value": "No", "odd": "2.15"},
                                ],
                            }
                        ],
                    },
                ],
            }
        ]
    }

    rows = normalize_odds_payload(
        fixture_id=2101,
        payload=payload,
        source="api_football",
        allowed_bookmaker_ids=(11,),
        allowed_market_ids=(1, 5, 8, 45),
    )

    assert len(rows) == 2
    assert {int(row["bookmaker_id"]) for row in rows} == {11}
    assert {int(row["market_id"]) for row in rows} == {8}


def test_persist_upsert_refreshes_bookmaker_name_and_canonicalizes_provider_selection():
    conn = sqlite3.connect(":memory:")
    ensure_odds_snapshots_schema(conn)

    first = {
        "fixture_id": 3001,
        "market_id": 8,
        "market_key": "btts",
        "line": None,
        "selection_key": "yes",
        "provider_selection": "  Yes ",
        "bookmaker_id": 11,
        "bookmaker_name": "Bookmaker Old",
        "odds": 1.91,
        "source": "api_football",
        "raw_json": "{\"step\":1}",
    }
    second = dict(first)
    second["bookmaker_name"] = "Bookmaker New"
    second["odds"] = 1.84
    second["raw_json"] = "{\"step\":2}"

    out_1 = persist_odds_snapshots(
        conn=conn,
        rows=[first],
        captured_at_utc="2026-02-07T10:00:00Z",
        is_closing=False,
    )
    out_2 = persist_odds_snapshots(
        conn=conn,
        rows=[second],
        captured_at_utc="2026-02-07T10:00:00Z",
        is_closing=False,
    )
    conn.commit()

    assert out_1["inserted"] == 1
    assert out_2["updated"] == 1

    row = conn.execute(
        """
        SELECT odds, bookmaker_name, provider_selection, raw_json
        FROM odds_snapshots
        WHERE fixture_id = ? AND market_id = ? AND selection_key = ?
        """,
        (3001, 8, "yes"),
    ).fetchone()
    assert row == (1.84, "Bookmaker New", "Yes", '{"step":2}')


def test_persist_closing_unsets_previous_closing_rows_for_same_key():
    conn = sqlite3.connect(":memory:")
    ensure_odds_snapshots_schema(conn)

    row_1 = {
        "fixture_id": 4001,
        "market_id": 45,
        "market_key": "corners_ou",
        "line": 9.5,
        "selection_key": "over",
        "provider_selection": "Over 9.5",
        "bookmaker_id": 11,
        "bookmaker_name": "Book A",
        "odds": 1.95,
        "source": "api_football",
        "raw_json": "{\"ver\":1}",
    }
    row_2 = dict(row_1)
    row_2["provider_selection"] = "Over 9.5 corners"
    row_2["odds"] = 1.88
    row_2["raw_json"] = "{\"ver\":2}"

    persist_odds_snapshots(
        conn=conn,
        rows=[row_1],
        captured_at_utc="2026-02-07T10:00:00Z",
        is_closing=True,
    )
    persist_odds_snapshots(
        conn=conn,
        rows=[row_2],
        captured_at_utc="2026-02-07T11:00:00Z",
        is_closing=True,
    )
    conn.commit()

    rows = conn.execute(
        """
        SELECT captured_at_utc, is_closing
        FROM odds_snapshots
        WHERE fixture_id = ? AND market_id = ? AND line = ? AND selection_key = ? AND bookmaker_id = ?
        ORDER BY captured_at_utc ASC
        """,
        (4001, 45, 9.5, "over", 11),
    ).fetchall()
    assert rows == [
        ("2026-02-07T10:00:00Z", 0),
        ("2026-02-07T11:00:00Z", 1),
    ]


def test_sync_odds_for_fixture_ids_with_mocked_provider():
    conn = sqlite3.connect(":memory:")
    ensure_odds_snapshots_schema(conn)

    def fake_fetch(fixture_id: int):
        if fixture_id == 5002:
            return {
                "payload": {"response": []},
                "api_error": {"reason": "provider_failure", "detail": "boom"},
            }
        return {
            "payload": {
                "response": [
                    {
                        "fixture": {"id": fixture_id},
                        "bookmakers": [
                            {
                                "id": 11,
                                "name": "1xBet",
                                "bets": [
                                    {
                                        "id": 1,
                                        "name": "Match Winner",
                                        "values": [
                                            {"value": " Team One ", "odd": "1.90"},
                                            {"value": "X", "odd": "3.20"},
                                            {"value": "Team Two", "odd": "4.00"},
                                        ],
                                    }
                                ],
                            }
                        ],
                    }
                ]
            },
            "api_error": None,
        }

    out = sync_odds_for_fixture_ids(
        conn=conn,
        fixture_ids=[5002, 5001, 5001],
        fetch_fixture_odds=fake_fetch,
        source="api_football",
        captured_at_utc="2026-02-07T10:00:00Z",
        is_closing=False,
        fixture_teams_by_id={
            5001: ("Team One", "Team Two"),
            5002: ("Other Home", "Other Away"),
        },
    )
    conn.commit()

    assert out["requested"] == 2
    assert out["processed"] == 1
    assert out["inserted"] == 3
    assert len(out["errors"]) == 1
    assert out["errors"][0]["fixture_id"] == 5002

    count = conn.execute("SELECT COUNT(*) FROM odds_snapshots WHERE fixture_id = 5001").fetchone()[0]
    assert count == 3
