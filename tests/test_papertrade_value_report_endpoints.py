from pathlib import Path
import sqlite3
import sys

import fastapi.concurrency
import fastapi.dependencies.utils
import fastapi.routing
import httpx
import pytest
import starlette.concurrency
import starlette.routing

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.append(str(BASE_DIR))

from backend import database  # noqa: E402
from backend.deps.auth import get_current_user  # noqa: E402
from backend.main import app  # noqa: E402
from backend.papertrade_scope import TARGET_BOOKMAKER_ID  # noqa: E402
from backend.services.odds_snapshots_service import ensure_odds_snapshots_schema  # noqa: E402


@pytest.fixture()
def anyio_backend():
    return "asyncio"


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
            odds_hash,
            captured_at_utc,
            is_closing,
            source,
            raw_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
            None,
            captured_at_utc,
            is_closing,
            source,
            "{}",
        ),
    )


@pytest.fixture()
async def api_client(monkeypatch, isolated_database):
    monkeypatch.setenv("SECRET_KEY", "test-secret-key")

    async def _run_direct(func, *args, **kwargs):
        return func(*args, **kwargs)

    monkeypatch.setattr(fastapi.routing, "run_in_threadpool", _run_direct)
    monkeypatch.setattr(fastapi.dependencies.utils, "run_in_threadpool", _run_direct)
    monkeypatch.setattr(fastapi.concurrency, "run_in_threadpool", _run_direct)
    monkeypatch.setattr(starlette.routing, "run_in_threadpool", _run_direct)
    monkeypatch.setattr(starlette.concurrency, "run_in_threadpool", _run_direct)

    app.dependency_overrides[get_current_user] = lambda: object()

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client

    app.dependency_overrides.pop(get_current_user, None)


@pytest.mark.anyio
async def test_value_report_count_chosen_is_closing_warning_and_as_of(monkeypatch, tmp_path, api_client):
    db_path = tmp_path / "value_report_main.db"
    monkeypatch.setenv("DATABASE_PATH", str(db_path))

    fixture_id = 1388506
    bookmaker_id = 11

    with sqlite3.connect(db_path) as conn:
        ensure_odds_snapshots_schema(conn)

        # closing-complete market 1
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

        # closing-incomplete market 8 + non-closing complete fallback
        _insert_snapshot(
            conn,
            fixture_id=fixture_id,
            market_id=8,
            line=None,
            selection_key="yes",
            provider_selection="Yes",
            bookmaker_id=bookmaker_id,
            odds=1.80,
            captured_at_utc="2026-02-14T02:00:00Z",
            is_closing=1,
        )
        _insert_snapshot(
            conn,
            fixture_id=fixture_id,
            market_id=8,
            line=None,
            selection_key="yes",
            provider_selection="Yes",
            bookmaker_id=bookmaker_id,
            odds=1.83,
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

        # market 45 incomplete in both states -> warning + skipped
        _insert_snapshot(
            conn,
            fixture_id=fixture_id,
            market_id=45,
            line=9.5,
            selection_key="over",
            provider_selection="Over 9.5",
            bookmaker_id=bookmaker_id,
            odds=1.95,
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
            odds=1.92,
            captured_at_utc="2026-02-14T04:30:00Z",
            is_closing=0,
        )
        conn.commit()

    response = await api_client.get(
        "/papertrade/value-report",
        params={
            "fixture_id": fixture_id,
            "bookmaker_id": bookmaker_id,
            "source": "api_football",
            "prefer_is_closing": "true",
            "min_prob": 0.4,
        },
    )
    assert response.status_code == 200, response.text
    data = response.json()

    assert data["count"] == len(data["items"])
    assert data["count"] == 5
    assert data["chosen_is_closing"] is None

    m1 = [item for item in data["items"] if item["market_id"] == 1]
    m8 = [item for item in data["items"] if item["market_id"] == 8]
    m45 = [item for item in data["items"] if item["market_id"] == 45]
    assert len(m1) == 3
    assert len(m8) == 2
    assert len(m45) == 0

    assert all(item["is_closing"] is True for item in m1)
    assert all(item["is_closing"] is False for item in m8)

    assert len(data["warnings"]) == 1
    warning = data["warnings"][0]
    assert warning["reason"] == "incomplete market-line (no complete selection set)"
    assert all(
        ("[model_source=heuristic_fallback;" in item["reason"]) or ("[model_source=calibrated_b2]" in item["reason"])
        for item in data["items"]
    )

    expected_as_of = max(item["captured_at_utc"] for item in data["items"])
    assert data["as_of_captured_at_utc"] == expected_as_of


@pytest.mark.anyio
async def test_value_report_chosen_is_closing_true(monkeypatch, tmp_path, api_client):
    db_path = tmp_path / "value_report_closing_true.db"
    monkeypatch.setenv("DATABASE_PATH", str(db_path))

    with sqlite3.connect(db_path) as conn:
        ensure_odds_snapshots_schema(conn)
        _insert_snapshot(
            conn,
            fixture_id=2001,
            market_id=1,
            line=None,
            selection_key="home",
            provider_selection="Home",
            bookmaker_id=11,
            odds=2.20,
            captured_at_utc="2026-02-14T01:00:00Z",
            is_closing=1,
        )
        _insert_snapshot(
            conn,
            fixture_id=2001,
            market_id=1,
            line=None,
            selection_key="draw",
            provider_selection="Draw",
            bookmaker_id=11,
            odds=3.00,
            captured_at_utc="2026-02-14T01:00:00Z",
            is_closing=1,
        )
        _insert_snapshot(
            conn,
            fixture_id=2001,
            market_id=1,
            line=None,
            selection_key="away",
            provider_selection="Away",
            bookmaker_id=11,
            odds=3.60,
            captured_at_utc="2026-02-14T01:00:00Z",
            is_closing=1,
        )
        conn.commit()

    response = await api_client.get(
        "/papertrade/value-report",
        params={
            "fixture_id": 2001,
            "bookmaker_id": 11,
            "source": "api_football",
            "prefer_is_closing": "true",
        },
    )
    assert response.status_code == 200, response.text
    data = response.json()

    assert data["count"] == len(data["items"]) == 3
    assert data["chosen_is_closing"] is True


@pytest.mark.anyio
async def test_value_report_chosen_is_closing_false(monkeypatch, tmp_path, api_client):
    db_path = tmp_path / "value_report_closing_false.db"
    monkeypatch.setenv("DATABASE_PATH", str(db_path))

    with sqlite3.connect(db_path) as conn:
        ensure_odds_snapshots_schema(conn)
        _insert_snapshot(
            conn,
            fixture_id=2002,
            market_id=8,
            line=None,
            selection_key="yes",
            provider_selection="Yes",
            bookmaker_id=11,
            odds=1.85,
            captured_at_utc="2026-02-14T01:00:00Z",
            is_closing=0,
        )
        _insert_snapshot(
            conn,
            fixture_id=2002,
            market_id=8,
            line=None,
            selection_key="no",
            provider_selection="No",
            bookmaker_id=11,
            odds=2.00,
            captured_at_utc="2026-02-14T01:00:00Z",
            is_closing=0,
        )
        conn.commit()

    response = await api_client.get(
        "/papertrade/value-report",
        params={
            "fixture_id": 2002,
            "bookmaker_id": 11,
            "source": "api_football",
            "prefer_is_closing": "false",
        },
    )
    assert response.status_code == 200, response.text
    data = response.json()

    assert data["count"] == len(data["items"]) == 2
    assert data["chosen_is_closing"] is False


@pytest.mark.anyio
@pytest.mark.parametrize("value", [-0.01, 1.01])
async def test_value_report_invalid_min_prob_returns_422(value, api_client):
    response = await api_client.get(
        "/papertrade/value-report",
        params={
            "fixture_id": 1001,
            "bookmaker_id": 11,
            "source": "api_football",
            "min_prob": value,
        },
    )
    assert response.status_code == 422, response.text


@pytest.mark.anyio
async def test_value_report_rejects_non_target_bookmaker(api_client):
    response = await api_client.get(
        "/papertrade/value-report",
        params={
            "fixture_id": 1001,
            "bookmaker_id": 4,
            "source": "api_football",
            "min_prob": 0.4,
        },
    )
    assert response.status_code == 422, response.text
    detail = response.json().get("detail")
    assert detail == f"bookmaker_id must be {int(TARGET_BOOKMAKER_ID)} for /papertrade/value-report."


@pytest.mark.anyio
async def test_value_report_invalid_source_returns_422(api_client):
    response = await api_client.get(
        "/papertrade/value-report",
        params={
            "fixture_id": 1001,
            "bookmaker_id": 11,
            "source": "invalid_source",
            "min_prob": 0.4,
        },
    )
    assert response.status_code == 422, response.text


@pytest.mark.anyio
async def test_value_report_ignores_rows_outside_stage_b_scope(monkeypatch, tmp_path, api_client):
    db_path = tmp_path / "value_report_scope_filter.db"
    monkeypatch.setenv("DATABASE_PATH", str(db_path))

    fixture_id = 21001
    with sqlite3.connect(db_path) as conn:
        ensure_odds_snapshots_schema(conn)
        _insert_snapshot(
            conn,
            fixture_id=fixture_id,
            market_id=8,
            line=None,
            selection_key="yes",
            provider_selection="Yes",
            bookmaker_id=11,
            odds=1.90,
            captured_at_utc="2026-02-14T08:00:00Z",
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
            captured_at_utc="2026-02-14T08:00:00Z",
            is_closing=0,
        )
        _insert_snapshot(
            conn,
            fixture_id=fixture_id,
            market_id=8,
            line=None,
            selection_key="yes",
            provider_selection="Yes",
            bookmaker_id=4,
            odds=1.82,
            captured_at_utc="2026-02-14T08:00:00Z",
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
            odds=2.02,
            captured_at_utc="2026-02-14T08:00:00Z",
            is_closing=0,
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
                "over",
                "Over 4.5",
                11,
                "1xBet",
                1.70,
                "2026-02-14T08:00:00Z",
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
                "2026-02-14T08:00:00Z",
                0,
                "api_football",
                "{}",
            ),
        )
        conn.commit()

    response = await api_client.get(
        "/papertrade/value-report",
        params={
            "fixture_id": fixture_id,
            "bookmaker_id": 11,
            "source": "api_football",
            "prefer_is_closing": "false",
            "min_prob": 0.4,
        },
    )
    assert response.status_code == 200, response.text
    payload = response.json()

    assert payload["count"] == 2
    assert {int(item["bookmaker_id"]) for item in payload["items"]} == {11}
    assert {int(item["market_id"]) for item in payload["items"]} == {8}


@pytest.mark.anyio
async def test_openapi_value_report_query_constraints(api_client):
    response = await api_client.get("/openapi.json")
    assert response.status_code == 200, response.text
    data = response.json()

    op = data["paths"]["/papertrade/value-report"]["get"]
    params = op["parameters"]

    min_prob_param = next(p for p in params if p["name"] == "min_prob")
    assert min_prob_param["schema"]["minimum"] == 0.0
    assert min_prob_param["schema"]["maximum"] == 1.0

    source_param = next(p for p in params if p["name"] == "source")
    source_schema = source_param["schema"]

    source_ref = source_schema.get("$ref")
    if not source_ref and source_schema.get("allOf"):
        source_ref = source_schema["allOf"][0].get("$ref")

    assert source_ref is not None
    source_component = source_ref.split("/")[-1]
    source_schema_obj = data["components"]["schemas"][source_component]
    source_enum = source_schema_obj.get("enum")
    if source_enum is None and "const" in source_schema_obj:
        source_enum = [source_schema_obj["const"]]
    assert source_enum is not None
    assert "api_football" in source_enum


@pytest.mark.anyio
async def test_value_report_same_request_twice_returns_identical_json(monkeypatch, tmp_path, api_client):
    db_path = tmp_path / "value_report_idempotent.db"
    monkeypatch.setenv("DATABASE_PATH", str(db_path))

    fixture_id = 3001
    with sqlite3.connect(db_path) as conn:
        ensure_odds_snapshots_schema(conn)
        _insert_snapshot(
            conn,
            fixture_id=fixture_id,
            market_id=1,
            line=None,
            selection_key="home",
            provider_selection="Home",
            bookmaker_id=11,
            odds=2.15,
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
            bookmaker_id=11,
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
            bookmaker_id=11,
            odds=3.40,
            captured_at_utc="2026-02-14T01:00:00Z",
            is_closing=0,
        )
        conn.commit()

    params = {
        "fixture_id": fixture_id,
        "bookmaker_id": 11,
        "source": "api_football",
        "prefer_is_closing": "false",
        "min_prob": 0.4,
    }
    first = await api_client.get("/papertrade/value-report", params=params)
    second = await api_client.get("/papertrade/value-report", params=params)

    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text
    assert first.json() == second.json()
