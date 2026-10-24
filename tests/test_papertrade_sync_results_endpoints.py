from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import sqlite3
import sys
import uuid

import fastapi.concurrency
import fastapi.dependencies.utils
import fastapi.routing
import httpx
import pytest
import starlette.concurrency
import starlette.routing
from fastapi.security import OAuth2PasswordRequestForm

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.append(str(BASE_DIR))

import fakeredis

from backend import database, schemas  # noqa: E402
from backend.main import app  # noqa: E402
from backend.routers import usuarios  # noqa: E402
from backend.services import api_cache_redis, api_football_service  # noqa: E402
from scripts.papertrade_value_signals import (  # noqa: E402
    ensure_fixtures_results_integrity,
    ensure_paper_bets_schema,
)


@pytest.fixture()
def anyio_backend():
    return "asyncio"


@pytest.fixture(autouse=True)
def _force_api_football_mode(monkeypatch):
    """Tests in this file mock api_football_service; force api_football mode."""
    import backend.config as _cfg
    import backend.services.unified_data_source as _uds
    monkeypatch.setattr(_cfg, "DATA_SOURCE_MODE", "api_football")
    monkeypatch.setattr(_uds, "DATA_SOURCE_MODE", "api_football")


def _new_email(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex}@example.com"


def _register_and_login_token(monkeypatch, *, admin: bool = True) -> str:
    email = _new_email("papertrade_sync")
    password = "Pass12345!"

    if admin:
        existing = os.getenv("ADMIN_EMAILS", "")
        admin_emails = [item.strip() for item in existing.split(",") if item.strip()]
        if email.lower() not in {item.lower() for item in admin_emails}:
            admin_emails.append(email)
        monkeypatch.setenv("ADMIN_EMAILS", ",".join(admin_emails))

    db = database.SessionLocal()
    try:
        usuarios.registrar_usuario(
            schemas.UsuarioCreate(email=email, password=password),
            db,
        )
        login_data = usuarios.login(
            form_data=OAuth2PasswordRequestForm(
                username=email,
                password=password,
                scope="",
                client_id=None,
                client_secret=None,
            ),
            db=db,
        )
        return str(login_data["access_token"])
    finally:
        db.close()


def _create_sync_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE fixtures_results (
            fixture_id INTEGER PRIMARY KEY,
            league_id INTEGER NOT NULL,
            season INTEGER NOT NULL,
            kickoff_utc TEXT NOT NULL,
            home_team TEXT NOT NULL,
            away_team TEXT NOT NULL,
            status TEXT NOT NULL,
            goals_home INTEGER,
            goals_away INTEGER,
            updated_at_utc TEXT NOT NULL
        );
        """
    )
    ensure_paper_bets_schema(conn)
    conn.commit()


def _insert_fixture_result_row(
    conn: sqlite3.Connection,
    fixture_id: int,
    status: str = "NS",
    kickoff_utc: str = "2020-02-07T19:30:00Z",
) -> None:
    conn.execute(
        """
        INSERT INTO fixtures_results (
            fixture_id, league_id, season, kickoff_utc, home_team, away_team,
            status, goals_home, goals_away, updated_at_utc
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            int(fixture_id),
            78,
            2025,
            str(kickoff_utc),
            "Team A",
            "Team B",
            str(status),
            None,
            None,
            "2026-02-01T00:00:00Z",
        ),
    )


def _insert_pending_bet(
    conn: sqlite3.Connection,
    fixture_id: int,
    *,
    snapshot_date: str = "2026-02-07",
    market_id: int = 5,
    selection_override: str | None = None,
    result: int | None = None,
) -> None:
    market_name_by_id = {
        5: "Goals Over/Under",
        8: "Both Teams Score",
    }
    selection_by_id = {
        5: "Over 2.5",
        8: "Yes",
    }
    conn.execute(
        """
        INSERT INTO paper_bets (
            snapshot_date,
            fixture_id,
            market_id,
            market_name,
            selection,
            bookmaker_exec_id,
            bookmaker_exec_name,
            odd_exec,
            picked_at_utc,
            result
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            str(snapshot_date),
            int(fixture_id),
            int(market_id),
            market_name_by_id.get(int(market_id), "Unknown"),
            str(selection_override)
            if selection_override is not None
            else selection_by_id.get(int(market_id), "Unknown"),
            11,
            "1xBet",
            2.0,
            "2026-02-07T10:00:00Z",
            result,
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

    async def _get_db_override():
        db = database.SessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[database.get_db] = _get_db_override

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client

    app.dependency_overrides.pop(database.get_db, None)


def _dummy_response(payload: dict, headers: dict | None = None):
    class DummyResp:
        status_code = 200
        text = "OK"

        def __init__(self, body: dict, hdrs: dict | None):
            self._body = body
            self.headers = hdrs or {}
            self.url = "https://v3.football.api-sports.io/fixtures"

        def raise_for_status(self):
            return None

        def json(self):
            return self._body

    return DummyResp(payload, headers)


@pytest.mark.anyio
async def test_sync_results_then_settle_happy_path(monkeypatch, tmp_path, api_client):
    db_path = tmp_path / "papertrade_sync_happy.db"
    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    token = _register_and_login_token(monkeypatch)
    headers = {"Authorization": f"Bearer {token}"}

    with sqlite3.connect(db_path) as conn:
        _create_sync_schema(conn)
        _insert_fixture_result_row(conn, fixture_id=91001, status="NS")
        _insert_pending_bet(conn, fixture_id=91001)
        conn.commit()

    monkeypatch.setenv("API_FOOTBALL_KEY", "fake-key")

    def fake_get(url, headers=None, params=None, timeout=None):
        assert "fixtures" in url
        assert params["ids"] == "91001"
        return _dummy_response(
            {
                "response": [
                    {
                        "fixture": {"id": 91001, "status": {"short": "FT"}, "date": "2026-02-07T19:30:00Z"},
                        "goals": {"home": 2, "away": 1},
                    }
                ]
            },
            headers={
                "x-ratelimit-requests-remaining": "900",
                "x-ratelimit-minute-remaining": "90",
            },
        )

    monkeypatch.setattr(api_football_service.requests, "get", fake_get, raising=False)

    sync_response = await api_client.post("/papertrade/sync-results", headers=headers)
    assert sync_response.status_code == 200, sync_response.text
    sync_data = sync_response.json()
    assert sync_data["requested"] == 1
    assert sync_data["targeted"] == 1
    assert sync_data["updated"] == 1
    assert sync_data["missing_fixture_ids"] == []

    # Mark bets as executed so settlement can proceed
    with sqlite3.connect(db_path) as conn:
        conn.execute("UPDATE paper_bets SET execution_status = 'executed' WHERE execution_status = 'pending_execution'")
        conn.commit()

    settle_response = await api_client.post("/papertrade/settle", headers=headers)
    assert settle_response.status_code == 200, settle_response.text
    assert settle_response.json()["settled_count"] >= 1

    with sqlite3.connect(db_path) as conn:
        bet_row = conn.execute(
            """
            SELECT result, roi, settled_at_utc
            FROM paper_bets
            WHERE fixture_id = ?
            """,
            (91001,),
        ).fetchone()
        assert bet_row is not None
        assert bet_row[0] in (0, 1)
        assert bet_row[1] is not None
        assert isinstance(bet_row[2], str) and bet_row[2].endswith("Z")


@pytest.mark.anyio
async def test_sync_results_requires_admin(monkeypatch, tmp_path, api_client):
    db_path = tmp_path / "papertrade_sync_requires_admin.db"
    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    token = _register_and_login_token(monkeypatch, admin=False)
    headers = {"Authorization": f"Bearer {token}"}

    response = await api_client.post("/papertrade/sync-results", headers=headers)
    assert response.status_code == 403, response.text
    assert response.json()["detail"] == "Requiere permisos de administrador"


@pytest.mark.anyio
async def test_sync_results_reports_missing_fixture_ids(monkeypatch, tmp_path, api_client):
    db_path = tmp_path / "papertrade_sync_missing.db"
    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    token = _register_and_login_token(monkeypatch)
    headers = {"Authorization": f"Bearer {token}"}

    with sqlite3.connect(db_path) as conn:
        _create_sync_schema(conn)
        _insert_pending_bet(conn, fixture_id=92001)
        conn.commit()

    monkeypatch.setenv("API_FOOTBALL_KEY", "fake-key")

    network_calls = {"count": 0}

    def fake_get(url, headers=None, params=None, timeout=None):
        network_calls["count"] += 1
        return _dummy_response({"response": []})

    monkeypatch.setattr(api_football_service.requests, "get", fake_get, raising=False)

    sync_response = await api_client.post(
        "/papertrade/sync-results",
        json={"fixture_ids": [92001]},
        headers=headers,
    )
    assert sync_response.status_code == 200, sync_response.text
    data = sync_response.json()
    assert data["requested"] == 1
    assert data["targeted"] == 0
    assert data["updated"] == 0
    assert data["missing_fixture_ids"] == [92001]
    assert network_calls["count"] == 0


@pytest.mark.anyio
async def test_sync_results_uses_cache_for_same_fixture_ids(monkeypatch, tmp_path, api_client):
    db_path = tmp_path / "papertrade_sync_cache.db"
    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    token = _register_and_login_token(monkeypatch)
    headers = {"Authorization": f"Bearer {token}"}

    with sqlite3.connect(db_path) as conn:
        _create_sync_schema(conn)
        _insert_fixture_result_row(conn, fixture_id=93001, status="NS")
        _insert_pending_bet(conn, fixture_id=93001)
        conn.commit()

    monkeypatch.setenv("API_FOOTBALL_KEY", "fake-key")

    fake_redis_client = fakeredis.FakeRedis(decode_responses=True)
    api_cache_redis.set_redis_client(fake_redis_client)

    network_calls = {"count": 0}

    def fake_get(url, headers=None, params=None, timeout=None):
        network_calls["count"] += 1
        return _dummy_response(
            {
                "response": [
                    {
                        "fixture": {"id": 93001, "status": {"short": "NS"}, "date": "2026-02-07T19:30:00Z"},
                        "goals": {"home": None, "away": None},
                    }
                ]
            },
            headers={
                "x-ratelimit-requests-remaining": "900",
                "x-ratelimit-minute-remaining": "90",
            },
        )

    monkeypatch.setattr(api_football_service.requests, "get", fake_get, raising=False)

    first = await api_client.post("/papertrade/sync-results", json={"fixture_ids": [93001]}, headers=headers)
    assert first.status_code == 200, first.text
    assert first.json()["api_calls"] == 1

    second = await api_client.post("/papertrade/sync-results", json={"fixture_ids": [93001]}, headers=headers)
    assert second.status_code == 200, second.text
    assert second.json()["api_calls"] == 0
    assert network_calls["count"] == 1

    api_cache_redis.reset_redis_client()


@pytest.mark.anyio
async def test_sync_results_formats_ids_with_hyphens_and_sorted_unique(monkeypatch, tmp_path, api_client):
    db_path = tmp_path / "papertrade_sync_ids_hyphen.db"
    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    token = _register_and_login_token(monkeypatch)
    headers = {"Authorization": f"Bearer {token}"}

    with sqlite3.connect(db_path) as conn:
        _create_sync_schema(conn)
        _insert_fixture_result_row(conn, fixture_id=94003, status="NS")
        _insert_fixture_result_row(conn, fixture_id=94001, status="NS")
        _insert_fixture_result_row(conn, fixture_id=94002, status="NS")
        conn.commit()

    monkeypatch.setenv("API_FOOTBALL_KEY", "fake-key")

    def fake_get(url, headers=None, params=None, timeout=None):
        assert "fixtures" in url
        assert params["ids"] == "94001-94002-94003"
        return _dummy_response(
            {
                "response": [
                    {
                        "fixture": {"id": 94001, "status": {"short": "NS"}, "date": "2026-02-07T19:30:00Z"},
                        "goals": {"home": None, "away": None},
                    },
                    {
                        "fixture": {"id": 94002, "status": {"short": "NS"}, "date": "2026-02-07T19:30:00Z"},
                        "goals": {"home": None, "away": None},
                    },
                    {
                        "fixture": {"id": 94003, "status": {"short": "NS"}, "date": "2026-02-07T19:30:00Z"},
                        "goals": {"home": None, "away": None},
                    },
                ]
            },
            headers={
                "x-ratelimit-requests-remaining": "900",
                "x-ratelimit-minute-remaining": "90",
            },
        )

    monkeypatch.setattr(api_football_service.requests, "get", fake_get, raising=False)

    sync_response = await api_client.post(
        "/papertrade/sync-results",
        json={"fixture_ids": [94003, 94001, 94002, 94003]},
        headers=headers,
    )
    assert sync_response.status_code == 200, sync_response.text
    data = sync_response.json()
    assert data["targeted"] == 3
    assert data["api_calls"] == 1
    assert data["api_error"] is None


@pytest.mark.anyio
async def test_sync_results_reports_api_error_when_fixture_fetch_returns_errors(monkeypatch, tmp_path, api_client):
    db_path = tmp_path / "papertrade_sync_api_errors.db"
    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    token = _register_and_login_token(monkeypatch)
    headers = {"Authorization": f"Bearer {token}"}

    with sqlite3.connect(db_path) as conn:
        _create_sync_schema(conn)
        _insert_fixture_result_row(conn, fixture_id=95001, status="NS")
        conn.commit()

    monkeypatch.setenv("API_FOOTBALL_KEY", "fake-key")

    def fake_get(url, headers=None, params=None, timeout=None):
        assert "fixtures" in url
        assert params["ids"] == "95001"
        return _dummy_response(
            {
                "response": [],
                "errors": {"ids": "Invalid ids format"},
            },
            headers={
                "x-ratelimit-requests-remaining": "900",
                "x-ratelimit-minute-remaining": "90",
            },
        )

    monkeypatch.setattr(api_football_service.requests, "get", fake_get, raising=False)

    sync_response = await api_client.post(
        "/papertrade/sync-results",
        json={"fixture_ids": [95001]},
        headers=headers,
    )
    assert sync_response.status_code == 200, sync_response.text
    data = sync_response.json()
    assert data["targeted"] == 1
    assert data["updated"] == 0
    assert data["not_returned_fixture_ids"] == []
    assert data["api_error"]["reason"] == "api_response_errors"
    assert data["api_error"]["errors"]["ids"] == "Invalid ids format"


@pytest.mark.anyio
async def test_sync_results_batches_more_than_20_fixture_ids(monkeypatch, tmp_path, api_client):
    db_path = tmp_path / "papertrade_sync_batches.db"
    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    token = _register_and_login_token(monkeypatch)
    headers = {"Authorization": f"Bearer {token}"}

    fixture_ids = list(range(96001, 96026))
    with sqlite3.connect(db_path) as conn:
        _create_sync_schema(conn)
        for fixture_id in fixture_ids:
            _insert_fixture_result_row(conn, fixture_id=fixture_id, status="NS")
        conn.commit()

    monkeypatch.setenv("API_FOOTBALL_KEY", "fake-key")

    ids_params_seen: list[str] = []

    def fake_get(url, headers=None, params=None, timeout=None):
        assert "fixtures" in url
        ids_param = str(params["ids"])
        ids_params_seen.append(ids_param)
        ids_chunk = [int(part) for part in ids_param.split("-") if part]

        return _dummy_response(
            {
                "response": [
                    {
                        "fixture": {"id": fixture_id, "status": {"short": "FT"}, "date": "2026-02-07T19:30:00Z"},
                        "goals": {"home": 1, "away": 0},
                    }
                    for fixture_id in ids_chunk
                ]
            },
            headers={
                "x-ratelimit-requests-remaining": "900",
                "x-ratelimit-minute-remaining": "90",
            },
        )

    monkeypatch.setattr(api_football_service.requests, "get", fake_get, raising=False)

    fake_redis = fakeredis.FakeRedis(decode_responses=True)
    api_cache_redis.set_redis_client(fake_redis)

    sync_response = await api_client.post(
        "/papertrade/sync-results",
        json={"fixture_ids": fixture_ids},
        headers=headers,
    )
    assert sync_response.status_code == 200, sync_response.text
    data = sync_response.json()
    assert data["requested"] == 25
    assert data["targeted"] == 25
    assert data["api_calls"] == 2
    assert data["updated"] == 25
    assert data["api_error"] is None
    assert len(ids_params_seen) == 2
    assert len(ids_params_seen[0].split("-")) == 20
    assert len(ids_params_seen[1].split("-")) == 5

    cached_keys = list(fake_redis.scan_iter(match="apicache:*"))
    assert len(cached_keys) == 2

    api_cache_redis.reset_redis_client()


@pytest.mark.anyio
async def test_sync_results_auto_selects_only_due_fixtures(monkeypatch, tmp_path, api_client):
    db_path = tmp_path / "papertrade_sync_due_only.db"
    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    token = _register_and_login_token(monkeypatch)
    headers = {"Authorization": f"Bearer {token}"}

    now_utc = datetime.now(timezone.utc)
    past_kickoff = (now_utc - timedelta(hours=2)).isoformat().replace("+00:00", "Z")
    future_kickoff = (now_utc + timedelta(hours=2)).isoformat().replace("+00:00", "Z")

    with sqlite3.connect(db_path) as conn:
        _create_sync_schema(conn)
        _insert_fixture_result_row(conn, fixture_id=97001, status="NS", kickoff_utc=past_kickoff)
        _insert_fixture_result_row(conn, fixture_id=97002, status="NS", kickoff_utc=future_kickoff)
        _insert_pending_bet(conn, fixture_id=97001)
        _insert_pending_bet(conn, fixture_id=97002)
        conn.commit()

    monkeypatch.setenv("API_FOOTBALL_KEY", "fake-key")

    def fake_get(url, headers=None, params=None, timeout=None):
        assert "fixtures" in url
        # Only due fixture should be auto-selected when payload fixture_ids is omitted.
        assert params["ids"] == "97001"
        return _dummy_response(
            {
                "response": [
                    {
                        "fixture": {"id": 97001, "status": {"short": "FT"}, "date": past_kickoff},
                        "goals": {"home": 2, "away": 1},
                    }
                ]
            },
            headers={
                "x-ratelimit-requests-remaining": "900",
                "x-ratelimit-minute-remaining": "90",
            },
        )

    monkeypatch.setattr(api_football_service.requests, "get", fake_get, raising=False)

    sync_response = await api_client.post("/papertrade/sync-results", headers=headers)
    assert sync_response.status_code == 200, sync_response.text
    data = sync_response.json()
    assert data["requested"] == 1
    assert data["targeted"] == 1
    assert data["updated"] == 1
    assert data["api_error"] is None

    with sqlite3.connect(db_path) as conn:
        rows = conn.execute(
            """
            SELECT fixture_id, status
            FROM fixtures_results
            WHERE fixture_id IN (?, ?)
            ORDER BY fixture_id ASC
            """,
            (97001, 97002),
        ).fetchall()
    assert rows[0][0] == 97001 and rows[0][1] == "FT"
    assert rows[1][0] == 97002 and rows[1][1] == "NS"


@pytest.mark.anyio
async def test_papertrade_pending_returns_distinct_fixture_rows_with_market_counts(monkeypatch, tmp_path, api_client):
    db_path = tmp_path / "papertrade_pending_compact.db"
    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    token = _register_and_login_token(monkeypatch)
    headers = {"Authorization": f"Bearer {token}"}

    with sqlite3.connect(db_path) as conn:
        _create_sync_schema(conn)
        _insert_fixture_result_row(
            conn,
            fixture_id=97101,
            status="NS",
            kickoff_utc="2026-02-07T19:30:00Z",
        )
        _insert_fixture_result_row(
            conn,
            fixture_id=97102,
            status="HT",
            kickoff_utc="2026-02-07T17:30:00Z",
        )
        _insert_fixture_result_row(
            conn,
            fixture_id=97103,
            status="NS",
            kickoff_utc="2026-02-08T19:30:00Z",
        )
        _insert_pending_bet(conn, fixture_id=97101, snapshot_date="2026-02-07", market_id=5)
        _insert_pending_bet(conn, fixture_id=97101, snapshot_date="2026-02-07", market_id=8)
        _insert_pending_bet(conn, fixture_id=97102, snapshot_date="2026-02-07", market_id=5)
        _insert_pending_bet(
            conn,
            fixture_id=97102,
            snapshot_date="2026-02-07",
            market_id=5,
            selection_override="Under 2.5",
        )
        _insert_pending_bet(conn, fixture_id=97103, snapshot_date="2026-02-08", market_id=8)
        _insert_pending_bet(
            conn,
            fixture_id=97103,
            snapshot_date="2026-02-08",
            market_id=8,
            selection_override="No",
            result=1,
        )
        conn.commit()

    response_filtered = await api_client.get(
        "/papertrade/pending",
        params={"snapshot_date": "2026-02-07"},
        headers=headers,
    )
    assert response_filtered.status_code == 200, response_filtered.text
    filtered = response_filtered.json()
    assert filtered["snapshot_date"] == "2026-02-07"
    assert filtered["pending_count"] == 4
    assert filtered["fixture_count"] == 2
    assert filtered["limit"] == 50

    by_fixture = {int(item["fixture_id"]): item for item in filtered["fixtures"]}
    assert set(by_fixture.keys()) == {97101, 97102}
    assert by_fixture[97101]["status"] == "NS"
    assert by_fixture[97101]["kickoff_utc"] == "2026-02-07T19:30:00Z"
    assert by_fixture[97101]["counts_by_market_id"] == {"5": 1, "8": 1}
    assert by_fixture[97101]["pending_rows"] == 2
    assert by_fixture[97102]["status"] == "HT"
    assert by_fixture[97102]["counts_by_market_id"] == {"5": 2}
    assert by_fixture[97102]["pending_rows"] == 2

    response_latest = await api_client.get("/papertrade/pending", headers=headers)
    assert response_latest.status_code == 200, response_latest.text
    latest = response_latest.json()
    assert latest["snapshot_date"] == "2026-02-08"
    assert latest["pending_count"] == 1
    assert latest["fixture_count"] == 1
    assert int(latest["fixtures"][0]["fixture_id"]) == 97103
    assert latest["fixtures"][0]["counts_by_market_id"] == {"8": 1}


@pytest.mark.anyio
async def test_sync_results_dry_run_returns_targeted_fixture_ids_without_api_calls(monkeypatch, tmp_path, api_client):
    db_path = tmp_path / "papertrade_sync_dry_run.db"
    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    monkeypatch.delenv("API_FOOTBALL_KEY", raising=False)
    token = _register_and_login_token(monkeypatch)
    headers = {"Authorization": f"Bearer {token}"}

    now_utc = datetime.now(timezone.utc)
    past_kickoff = (now_utc - timedelta(hours=2)).isoformat().replace("+00:00", "Z")
    future_kickoff = (now_utc + timedelta(hours=2)).isoformat().replace("+00:00", "Z")

    with sqlite3.connect(db_path) as conn:
        _create_sync_schema(conn)
        _insert_fixture_result_row(conn, fixture_id=97201, status="NS", kickoff_utc=past_kickoff)
        _insert_fixture_result_row(conn, fixture_id=97202, status="FT", kickoff_utc=past_kickoff)
        _insert_fixture_result_row(conn, fixture_id=97203, status="NS", kickoff_utc=future_kickoff)
        _insert_pending_bet(conn, fixture_id=97201)
        _insert_pending_bet(conn, fixture_id=97202)
        _insert_pending_bet(conn, fixture_id=97203)
        conn.commit()

    api_calls = {"count": 0}

    def fake_fetch_fixtures_by_ids_meta(_fixture_ids):
        api_calls["count"] += 1
        raise AssertionError("fetch_fixtures_by_ids_meta should not be called in dry_run mode")

    monkeypatch.setattr(
        api_football_service,
        "fetch_fixtures_by_ids_meta",
        fake_fetch_fixtures_by_ids_meta,
    )

    response = await api_client.post("/papertrade/sync-results?dry_run=true", headers=headers)
    assert response.status_code == 200, response.text
    data = response.json()

    assert data["dry_run"] is True
    assert data["requested"] == 2
    assert data["targeted"] == 1
    assert data["api_calls"] == 0
    assert data["updated"] == 0
    assert data["targeted_fixture_ids"] == [97201]
    assert api_calls["count"] == 0

    decisions = {int(item["fixture_id"]): item for item in data["fixture_decisions"]}
    assert decisions[97201]["targeted"] is True
    assert decisions[97201]["status"] == "NS"
    assert "due_kickoff_gate" in str(decisions[97201]["reason"])
    assert decisions[97202]["targeted"] is False
    assert decisions[97202]["status"] == "FT"
    assert decisions[97202]["reason"] == "status_is_final"
    assert 97203 not in decisions


@pytest.mark.anyio
async def test_sync_results_non_final_status_forces_goals_null(monkeypatch, tmp_path, api_client):
    db_path = tmp_path / "papertrade_sync_non_final_goals_null.db"
    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    monkeypatch.setenv("API_FOOTBALL_KEY", "fake-key")
    token = _register_and_login_token(monkeypatch)
    headers = {"Authorization": f"Bearer {token}"}

    with sqlite3.connect(db_path) as conn:
        _create_sync_schema(conn)
        _insert_fixture_result_row(conn, fixture_id=98001, status="NS")
        conn.commit()

    def fake_fetch_fixtures_by_ids_meta(ids):
        assert ids == [98001]
        return {
            "fixtures": [
                {
                    "fixture": {"id": 98001, "status": {"short": "NS"}, "date": "2026-02-07T19:30:00Z"},
                    "goals": {"home": 2, "away": 1},
                }
            ],
            "api_calls": 1,
            "rate_limited": False,
            "api_error": None,
        }

    monkeypatch.setattr(
        api_football_service,
        "fetch_fixtures_by_ids_meta",
        fake_fetch_fixtures_by_ids_meta,
    )

    response = await api_client.post(
        "/papertrade/sync-results",
        json={"fixture_ids": [98001]},
        headers=headers,
    )
    assert response.status_code == 200, response.text

    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            """
            SELECT status, goals_home, goals_away
            FROM fixtures_results
            WHERE fixture_id = ?
            """,
            (98001,),
        ).fetchone()
    assert row is not None
    assert row[0] == "NS"
    assert row[1] is None
    assert row[2] is None


@pytest.mark.anyio
async def test_sync_results_final_status_persists_goals(monkeypatch, tmp_path, api_client):
    db_path = tmp_path / "papertrade_sync_final_goals_set.db"
    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    monkeypatch.setenv("API_FOOTBALL_KEY", "fake-key")
    token = _register_and_login_token(monkeypatch)
    headers = {"Authorization": f"Bearer {token}"}

    with sqlite3.connect(db_path) as conn:
        _create_sync_schema(conn)
        _insert_fixture_result_row(conn, fixture_id=98002, status="NS")
        conn.commit()

    def fake_fetch_fixtures_by_ids_meta(ids):
        assert ids == [98002]
        return {
            "fixtures": [
                {
                    "fixture": {"id": 98002, "status": {"short": "FT"}, "date": "2026-02-07T19:30:00Z"},
                    "goals": {"home": 2, "away": 1},
                }
            ],
            "api_calls": 1,
            "rate_limited": False,
            "api_error": None,
        }

    monkeypatch.setattr(
        api_football_service,
        "fetch_fixtures_by_ids_meta",
        fake_fetch_fixtures_by_ids_meta,
    )

    response = await api_client.post(
        "/papertrade/sync-results",
        json={"fixture_ids": [98002]},
        headers=headers,
    )
    assert response.status_code == 200, response.text

    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            """
            SELECT status, goals_home, goals_away
            FROM fixtures_results
            WHERE fixture_id = ?
            """,
            (98002,),
        ).fetchone()
    assert row is not None
    assert row[0] == "FT"
    assert row[1] == 2
    assert row[2] == 1


def test_fixtures_results_trigger_clears_non_final_goals(tmp_path):
    db_path = tmp_path / "papertrade_sync_trigger_enforcement.db"

    with sqlite3.connect(db_path) as conn:
        _create_sync_schema(conn)
        _insert_fixture_result_row(conn, fixture_id=98003, status="FT")
        conn.execute(
            """
            UPDATE fixtures_results
            SET goals_home = ?, goals_away = ?
            WHERE fixture_id = ?
            """,
            (1, 0, 98003),
        )
        ensure_fixtures_results_integrity(conn)
        conn.execute(
            """
            UPDATE fixtures_results
            SET status = ?, goals_home = ?, goals_away = ?
            WHERE fixture_id = ?
            """,
            ("NS", 9, 9, 98003),
        )
        row = conn.execute(
            """
            SELECT status, goals_home, goals_away
            FROM fixtures_results
            WHERE fixture_id = ?
            """,
            (98003,),
        ).fetchone()

    assert row is not None
    assert row[0] == "NS"
    assert row[1] is None
    assert row[2] is None
