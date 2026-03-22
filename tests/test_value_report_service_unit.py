import sqlite3
import sys
from pathlib import Path

import pandas as pd
import pytest

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.append(str(BASE_DIR))

from backend.ml.b2.constants import FEATURE_NAMES
from backend.schemas import WarningReason
from backend.services.odds_snapshots_service import ensure_odds_snapshots_schema
import backend.services.value_report_service as value_report_service
from backend.services import recommendation_guardrails_metrics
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
        INSERT OR REPLACE INTO odds_snapshots (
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
    assert warning["closing_selection_count"] == 0
    assert warning["non_closing_selection_count"] == 1


def test_value_report_drops_stale_snapshot_rows_by_ttl() -> None:
    recommendation_guardrails_metrics.reset()
    conn = sqlite3.connect(":memory:")
    ensure_odds_snapshots_schema(conn)

    fixture_id = 1388508
    bookmaker_id = 11

    # Two selections are stale vs the latest snapshot (more than 120 minutes old).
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
        is_closing=0,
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
        is_closing=0,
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
        captured_at_utc="2026-02-14T06:00:00Z",
        is_closing=0,
    )
    conn.commit()

    out = build_value_report(
        conn,
        fixture_id=fixture_id,
        bookmaker_id=bookmaker_id,
        source="api_football",
        prefer_is_closing=False,
        min_prob=0.40,
        max_snapshot_age_minutes=120,
    )

    # After freshness filtering, market 1 loses completeness and must be skipped.
    assert out["items"] == []
    assert out["count"] == 0
    assert out["as_of_captured_at_utc"] is None
    assert len(out["warnings"]) == 1
    assert out["warnings"][0]["market_id"] == 1
    assert out["warnings"][0]["reason"] == WarningReason.INCOMPLETE_MARKET_LINE
    snapshot = recommendation_guardrails_metrics.snapshot()
    assert snapshot["value_report_skip_stale_snapshot"] >= 2


def test_value_report_uses_calibrated_model_or_fallback_with_provenance(monkeypatch) -> None:
    class StubModel:
        def predict_proba(self, X):
            assert isinstance(X, pd.DataFrame)
            return [[0.7, 0.3]]

    conn = sqlite3.connect(":memory:")
    ensure_odds_snapshots_schema(conn)

    fixture_id = 1388601
    bookmaker_id = 11
    _insert_snapshot(
        conn,
        fixture_id=fixture_id,
        market_id=8,
        line=None,
        selection_key="yes",
        provider_selection="Yes",
        bookmaker_id=bookmaker_id,
        odds=1.80,
        captured_at_utc="2026-02-14T01:00:00Z",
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
        captured_at_utc="2026-02-14T01:00:00Z",
        is_closing=0,
    )
    conn.commit()

    def fake_get_market_bundle(market_id: int, league_id=None, line=None):
        if int(market_id) != 8:
            return None, "B2_MODEL_NOT_FOUND"
        return (
            {
                "model": StubModel(),
                "metadata": {
                    "feature_names": list(FEATURE_NAMES),
                    "class_order": ["yes", "no"],
                    "last_n": 10,
                },
            },
            None,
        )

    monkeypatch.setattr(value_report_service, "get_market_bundle", fake_get_market_bundle)
    monkeypatch.setattr(
        value_report_service,
        "build_b2_runtime_feature_vector",
        lambda conn, fixture_id, last_n: {feature: float(idx + 1) for idx, feature in enumerate(FEATURE_NAMES)},
    )

    out_model = build_value_report(
        conn,
        fixture_id=fixture_id,
        bookmaker_id=bookmaker_id,
        source="api_football",
        prefer_is_closing=False,
        min_prob=0.40,
    )
    probs_by_sel = {item["selection_key"]: item["model_prob"] for item in out_model["items"]}
    assert probs_by_sel["yes"] == pytest.approx(0.7)
    assert probs_by_sel["no"] == pytest.approx(0.3)
    assert all(item["reason"].endswith("[model_source=calibrated_b2]") for item in out_model["items"])

    monkeypatch.setattr(value_report_service, "get_market_bundle", lambda market_id, league_id=None, line=None: (None, "B2_MODEL_NOT_FOUND"))

    out_fallback = build_value_report(
        conn,
        fixture_id=fixture_id,
        bookmaker_id=bookmaker_id,
        source="api_football",
        prefer_is_closing=False,
        min_prob=0.40,
    )
    assert all(
        "[model_source=heuristic_fallback; fallback_reason=B2_MODEL_NOT_FOUND]" in item["reason"]
        for item in out_fallback["items"]
    )


def test_value_report_filters_non_target_bookmaker_and_market_ids_at_query_level() -> None:
    conn = sqlite3.connect(":memory:")
    ensure_odds_snapshots_schema(conn)

    fixture_id = 1388701

    # In-scope rows (bookmaker 11, market 8) -> should remain.
    _insert_snapshot(
        conn,
        fixture_id=fixture_id,
        market_id=8,
        line=None,
        selection_key="yes",
        provider_selection="Yes",
        bookmaker_id=11,
        odds=1.90,
        captured_at_utc="2026-02-14T09:00:00Z",
        is_closing=0,
    )
    _insert_snapshot(
        conn,
        fixture_id=fixture_id,
        market_id=8,
        line=None,
        selection_key="no",
        provider_selection="No",
        bookmaker_id=11,
        odds=1.95,
        captured_at_utc="2026-02-14T09:00:00Z",
        is_closing=0,
    )

    # Out-of-scope bookmaker rows (bookmaker 4) -> should be excluded.
    _insert_snapshot(
        conn,
        fixture_id=fixture_id,
        market_id=8,
        line=None,
        selection_key="yes",
        provider_selection="Yes",
        bookmaker_id=4,
        odds=1.80,
        captured_at_utc="2026-02-14T09:00:00Z",
        is_closing=0,
    )
    _insert_snapshot(
        conn,
        fixture_id=fixture_id,
        market_id=8,
        line=None,
        selection_key="no",
        provider_selection="No",
        bookmaker_id=4,
        odds=2.05,
        captured_at_utc="2026-02-14T09:00:00Z",
        is_closing=0,
    )

    # Out-of-scope market rows (market 99) -> should be excluded.
    conn.execute(
        """
        INSERT OR REPLACE INTO odds_snapshots (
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
            99,
            "unsupported_market",
            4.5,
            "over",
            "Over 4.5",
            11,
            "1xBet",
            1.70,
            "2026-02-14T09:00:00Z",
            0,
            "api_football",
            "{}",
        ),
    )
    conn.execute(
        """
        INSERT OR REPLACE INTO odds_snapshots (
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
            99,
            "unsupported_market",
            4.5,
            "under",
            "Under 4.5",
            11,
            "1xBet",
            2.20,
            "2026-02-14T09:00:00Z",
            0,
            "api_football",
            "{}",
        ),
    )
    conn.commit()

    out = build_value_report(
        conn,
        fixture_id=fixture_id,
        bookmaker_id=11,
        source="api_football",
        prefer_is_closing=False,
        min_prob=0.40,
    )

    assert out["count"] == 2
    assert {int(item["bookmaker_id"]) for item in out["items"]} == {11}
    assert {int(item["market_id"]) for item in out["items"]} == {8}
