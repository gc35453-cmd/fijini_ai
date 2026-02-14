import sqlite3
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.append(str(BASE_DIR))

from backend.schemas import WarningReason
from backend.services.odds_snapshots_service import ensure_odds_snapshots_schema
from backend.services.value_report_service import build_value_report


def _insert_snapshot(
    conn: sqlite3.Connection,
    *,
    fixture_id: int,
    market_id: int,
    line: float | None,
    selection_key: str,
    provider_selection: str,
    bookmaker_id: int,
    odds: float,
    captured_at_utc: str,
    is_closing: int,
    source: str = "api_football",
) -> None:
    conn.execute(
        """
        INSERT INTO odds_snapshots (
            fixture_id,
            market_id,
            market_key,
            line,
            selection_key,
            provider_selection,
            bookmaker_id,
            bookmaker_name,
            odds,
            captured_at_utc,
            is_closing,
            source,
            raw_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            fixture_id,
            market_id,
            {
                1: "match_1x2",
                5: "ou_2_5",
                8: "btts",
                45: "corners_ou",
            }[market_id],
            line,
            selection_key,
            provider_selection,
            bookmaker_id,
            "1xBet",
            odds,
            captured_at_utc,
            is_closing,
            source,
            "{}",
        ),
    )


def test_prefer_closing_falls_back_to_complete_non_closing_and_as_of_matches_max_timestamp() -> None:
    conn = sqlite3.connect(":memory:")
    ensure_odds_snapshots_schema(conn)

    fixture_id = 1388506
    bookmaker_id = 11

    # market 1 complete in closing
    _insert_snapshot(
        conn,
        fixture_id=fixture_id,
        market_id=1,
        line=None,
        selection_key="home",
        provider_selection="Home",
        bookmaker_id=bookmaker_id,
        odds=2.10,
        captured_at_utc="2026-02-14T01:00:00Z",
        is_closing=1,
    )
    _insert_snapshot(
        conn,
        fixture_id=fixture_id,
        market_id=1,
        line=None,
        selection_key="draw",
        provider_selection="Draw",
        bookmaker_id=bookmaker_id,
        odds=3.20,
        captured_at_utc="2026-02-14T01:00:00Z",
        is_closing=1,
    )
    _insert_snapshot(
        conn,
        fixture_id=fixture_id,
        market_id=1,
        line=None,
        selection_key="away",
        provider_selection="Away",
        bookmaker_id=bookmaker_id,
        odds=3.40,
        captured_at_utc="2026-02-14T01:00:00Z",
        is_closing=1,
    )

    # market 8 closing is incomplete (only yes)
    _insert_snapshot(
        conn,
        fixture_id=fixture_id,
        market_id=8,
        line=None,
        selection_key="yes",
        provider_selection="Yes",
        bookmaker_id=bookmaker_id,
        odds=1.82,
        captured_at_utc="2026-02-14T02:00:00Z",
        is_closing=1,
    )

    # market 8 non-closing is complete -> should be chosen as fallback
    _insert_snapshot(
        conn,
        fixture_id=fixture_id,
        market_id=8,
        line=None,
        selection_key="yes",
        provider_selection="Yes",
        bookmaker_id=bookmaker_id,
        odds=1.85,
        captured_at_utc="2026-02-14T03:00:00Z",
        is_closing=0,
    )
    _insert_snapshot(
        conn,
        fixture_id=fixture_id,
        market_id=8,
        line=None,
        selection_key="no",
        provider_selection="No",
        bookmaker_id=bookmaker_id,
        odds=2.00,
        captured_at_utc="2026-02-14T03:00:00Z",
        is_closing=0,
    )

    conn.commit()

    out = build_value_report(
        conn,
        fixture_id=fixture_id,
        bookmaker_id=bookmaker_id,
        source="api_football",
        prefer_is_closing=True,
        min_prob=0.40,
    )

    assert out["count"] == len(out["items"])
    assert out["count"] == 5
    assert out["warnings"] == []

    m1 = [item for item in out["items"] if item["market_id"] == 1]
    m8 = [item for item in out["items"] if item["market_id"] == 8]

    assert len(m1) == 3
    assert len(m8) == 2
    assert all(item["is_closing"] is True for item in m1)
    assert all(item["is_closing"] is False for item in m8)

    expected_as_of = max(item["captured_at_utc"] for item in out["items"])
    assert out["as_of_captured_at_utc"] == expected_as_of
    assert out["as_of_captured_at_utc"] == "2026-02-14T03:00:00Z"


def test_skips_market_line_when_no_complete_set_and_emits_typed_warning() -> None:
    conn = sqlite3.connect(":memory:")
    ensure_odds_snapshots_schema(conn)

    fixture_id = 1388507
    bookmaker_id = 11

    # market 45 incomplete in both closing and non-closing
    _insert_snapshot(
        conn,
        fixture_id=fixture_id,
        market_id=45,
        line=9.5,
        selection_key="over",
        provider_selection="Over 9.5",
        bookmaker_id=bookmaker_id,
        odds=1.90,
        captured_at_utc="2026-02-14T04:00:00Z",
        is_closing=1,
    )
    _insert_snapshot(
        conn,
        fixture_id=fixture_id,
        market_id=45,
        line=9.5,
        selection_key="over",
        provider_selection="Over 9.5",
        bookmaker_id=bookmaker_id,
        odds=1.95,
        captured_at_utc="2026-02-14T05:00:00Z",
        is_closing=0,
    )

    conn.commit()

    out = build_value_report(
        conn,
        fixture_id=fixture_id,
        bookmaker_id=bookmaker_id,
        source="api_football",
        prefer_is_closing=True,
        min_prob=0.40,
    )

    assert out["items"] == []
    assert out["count"] == 0
    assert out["as_of_captured_at_utc"] is None
    assert len(out["warnings"]) == 1

    warning = out["warnings"][0]
    assert warning["fixture_id"] == fixture_id
    assert warning["market_id"] == 45
    assert warning["line"] == 9.5
    assert warning["reason"] == WarningReason.INCOMPLETE_MARKET_LINE
    assert WarningReason.INCOMPLETE_MARKET_LINE.value == "incomplete market-line (no complete selection set)"
    assert warning["required_selection_count"] == 2
    assert warning["closing_selection_count"] == 1
    assert warning["non_closing_selection_count"] == 1
