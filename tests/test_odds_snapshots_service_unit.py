import sqlite3
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.services.odds_snapshots_service import (  # noqa: E402
    API_FOOTBALL_ODDS_FIXTURE_ID_MAX_DIGITS,
    canonicalize_provider_selection,
    compute_odds_hash,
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

    assert len(rows) == 12
    by_market = {}
    for row in rows:
        by_market.setdefault(int(row["market_id"]), []).append(row)
        assert row["source"] == "api_football"
        assert "  " not in str(row["provider_selection"])

    assert set(by_market.keys()) == {1, 5, 8, 45, 80}
    assert {row["selection_key"] for row in by_market[1]} == {"home", "draw", "away"}
    assert {row["line"] for row in by_market[5]} == {2.5, 3.5}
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


# ---------------------------------------------------------------------------
# odds_hash tests
# ---------------------------------------------------------------------------

def test_compute_odds_hash_deterministic():
    """Same odds value always produces the same hash."""
    h1 = compute_odds_hash(1.95)
    h2 = compute_odds_hash(1.95)
    assert h1 == h2
    assert len(h1) == 16


def test_compute_odds_hash_different_for_different_odds():
    assert compute_odds_hash(1.95) != compute_odds_hash(1.96)


def test_sync_odds_reports_incompatible_fixture_ids_without_calling_provider():
    conn = sqlite3.connect(":memory:")
    ensure_odds_snapshots_schema(conn)
    calls: list[int] = []

    def fake_fetch(fixture_id: int):
        calls.append(int(fixture_id))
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
                                            {"value": "Home", "odd": "1.90"},
                                            {"value": "X", "odd": "3.20"},
                                            {"value": "Away", "odd": "4.00"},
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
        fixture_ids=[12001, 1234567890123],
        fetch_fixture_odds=fake_fetch,
        source="api_football",
        captured_at_utc="2026-02-07T10:00:00Z",
        is_closing=False,
        fixture_teams_by_id={12001: ("Home", "Away"), 1234567890123: ("Long", "Fixture")},
        max_fixture_id_digits=API_FOOTBALL_ODDS_FIXTURE_ID_MAX_DIGITS,
    )
    conn.commit()

    assert calls == [12001]
    assert out["requested"] == 2
    assert out["eligible"] == 1
    assert out["processed"] == 1
    assert out["inserted"] == 3
    assert out["incompatible_fixture_ids_count"] == 1
    assert out["incompatible_fixture_ids"] == [1234567890123]
    assert out["remote_error_count"] == 0
    assert out["local_error_count"] == 0
    assert out["provider_fixture_id_constraint"] == "fixture_id_digits <= 10"
    assert out["errors"][0]["error"]["reason"] == "incompatible_fixture_id"
    assert out["errors"][0]["error"]["source"] == "local_validation"


def _make_row(**overrides):
    base = {
        "fixture_id": 6001,
        "market_id": 1,
        "market_key": "match_1x2",
        "line": None,
        "selection_key": "home",
        "provider_selection": "Home",
        "bookmaker_id": 11,
        "bookmaker_name": "1xBet",
        "odds": 2.10,
        "source": "api_football",
        "raw_json": '{"test":true}',
    }
    base.update(overrides)
    return base


def test_persist_skips_when_odds_unchanged():
    """Same odds at different timestamps → refreshed (not a new row)."""
    conn = sqlite3.connect(":memory:")
    ensure_odds_snapshots_schema(conn)

    row = _make_row()
    out_1 = persist_odds_snapshots(conn=conn, rows=[row], captured_at_utc="2026-03-01T10:00:00Z", is_closing=False)
    out_2 = persist_odds_snapshots(conn=conn, rows=[row], captured_at_utc="2026-03-01T11:00:00Z", is_closing=False)
    conn.commit()

    assert out_1["inserted"] == 1
    assert out_2["refreshed"] == 1
    assert out_2["updated"] == 0
    assert out_2["inserted"] == 0

    count = conn.execute("SELECT COUNT(*) FROM odds_snapshots WHERE fixture_id = 6001").fetchone()[0]
    assert count == 1  # No duplicate rows


def test_persist_updates_when_odds_change():
    """Different odds → updated (line movement detected)."""
    conn = sqlite3.connect(":memory:")
    ensure_odds_snapshots_schema(conn)

    row_1 = _make_row(odds=2.10)
    row_2 = _make_row(odds=2.25)

    out_1 = persist_odds_snapshots(conn=conn, rows=[row_1], captured_at_utc="2026-03-01T10:00:00Z", is_closing=False)
    out_2 = persist_odds_snapshots(conn=conn, rows=[row_2], captured_at_utc="2026-03-01T11:00:00Z", is_closing=False)
    conn.commit()

    assert out_1["inserted"] == 1
    assert out_2["updated"] == 1
    assert out_2["refreshed"] == 0

    row = conn.execute("SELECT odds, odds_hash FROM odds_snapshots WHERE fixture_id = 6001").fetchone()
    assert row[0] == 2.25
    assert row[1] == compute_odds_hash(2.25)


def test_persist_refreshes_timestamp_on_same_hash():
    """captured_at_utc is updated even when odds haven't changed."""
    conn = sqlite3.connect(":memory:")
    ensure_odds_snapshots_schema(conn)

    row = _make_row()
    persist_odds_snapshots(conn=conn, rows=[row], captured_at_utc="2026-03-01T10:00:00Z", is_closing=False)
    persist_odds_snapshots(conn=conn, rows=[row], captured_at_utc="2026-03-01T12:00:00Z", is_closing=False)
    conn.commit()

    ts = conn.execute("SELECT captured_at_utc FROM odds_snapshots WHERE fixture_id = 6001").fetchone()[0]
    assert ts == "2026-03-01T12:00:00Z"


def test_migration_deduplicates_existing_rows():
    """Old-schema table with duplicates → single row per key after migration."""
    conn = sqlite3.connect(":memory:")
    # Create old schema (with captured_at_utc in UNIQUE, no odds_hash column).
    conn.execute(
        """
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
            raw_json TEXT NOT NULL,
            UNIQUE(fixture_id, market_id, line, selection_key, provider_selection,
                   bookmaker_id, captured_at_utc, source)
        )
        """
    )
    # Insert two rows with same key but different captured_at_utc (old schema allows this).
    for ts in ("2026-03-01T10:00:00Z", "2026-03-01T11:00:00Z"):
        conn.execute(
            """
            INSERT INTO odds_snapshots (
                fixture_id, market_id, market_key, line, selection_key,
                provider_selection, bookmaker_id, bookmaker_name, odds,
                captured_at_utc, is_closing, source, raw_json
            ) VALUES (7001, 1, 'match_1x2', NULL, 'home', 'Home', 11, '1xBet',
                      1.95, ?, 0, 'api_football', '{}')
            """,
            (ts,),
        )
    conn.commit()
    assert conn.execute("SELECT COUNT(*) FROM odds_snapshots").fetchone()[0] == 2

    # Run migration via ensure_odds_snapshots_schema.
    ensure_odds_snapshots_schema(conn)
    conn.commit()

    # Should deduplicate to 1 row, keeping the latest timestamp.
    count = conn.execute("SELECT COUNT(*) FROM odds_snapshots").fetchone()[0]
    assert count == 1
    row = conn.execute("SELECT captured_at_utc, odds_hash FROM odds_snapshots").fetchone()
    assert row[0] == "2026-03-01T11:00:00Z"
    assert row[1] == compute_odds_hash(1.95)


def test_migration_idempotent():
    """Running ensure_odds_snapshots_schema twice doesn't break anything."""
    conn = sqlite3.connect(":memory:")
    ensure_odds_snapshots_schema(conn)
    ensure_odds_snapshots_schema(conn)  # Should be a no-op the second time.

    # Verify the table works.
    row = _make_row()
    out = persist_odds_snapshots(conn=conn, rows=[row], captured_at_utc="2026-03-01T10:00:00Z", is_closing=False)
    conn.commit()
    assert out["inserted"] == 1


def test_new_unique_constraint_no_captured_at():
    """Same key, different captured_at_utc → single row (not two)."""
    conn = sqlite3.connect(":memory:")
    ensure_odds_snapshots_schema(conn)

    row = _make_row()
    persist_odds_snapshots(conn=conn, rows=[row], captured_at_utc="2026-03-01T10:00:00Z", is_closing=False)
    persist_odds_snapshots(conn=conn, rows=[row], captured_at_utc="2026-03-01T11:00:00Z", is_closing=False)
    conn.commit()

    count = conn.execute("SELECT COUNT(*) FROM odds_snapshots WHERE fixture_id = 6001").fetchone()[0]
    assert count == 1


def test_drops_odds_prematch_table():
    """ensure_odds_snapshots_schema drops the orphaned odds_prematch table."""
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE odds_prematch (id INTEGER PRIMARY KEY)")
    conn.commit()
    assert conn.execute("SELECT 1 FROM sqlite_master WHERE name='odds_prematch'").fetchone()

    ensure_odds_snapshots_schema(conn)

    assert conn.execute("SELECT 1 FROM sqlite_master WHERE name='odds_prematch'").fetchone() is None
