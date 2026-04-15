from pathlib import Path
import os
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

from backend import database, schemas  # noqa: E402
from backend.main import app  # noqa: E402
from backend.papertrade_scope import TARGET_BOOKMAKER_ID  # noqa: E402
from backend.routers import usuarios  # noqa: E402
from backend.services import api_football_service  # noqa: E402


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
    email = _new_email("papertrade_sync_odds")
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


def _create_fixture_teams_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE fixtures_results (
            fixture_id INTEGER PRIMARY KEY,
            home_team TEXT,
            away_team TEXT
        );
        """
    )
    conn.commit()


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


@pytest.mark.anyio
async def test_sync_odds_happy_path_persists_normalized_rows(monkeypatch, tmp_path, api_client):
    db_path = tmp_path / "papertrade_sync_odds_happy.db"
    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    monkeypatch.setenv("API_FOOTBALL_KEY", "fake-key")
    token = _register_and_login_token(monkeypatch)
    headers = {"Authorization": f"Bearer {token}"}

    with sqlite3.connect(db_path) as conn:
        _create_fixture_teams_schema(conn)
        conn.execute(
            "INSERT INTO fixtures_results (fixture_id, home_team, away_team) VALUES (?, ?, ?)",
            (12001, "Team A", "Team B"),
        )
        conn.commit()

    def fake_fetch_odds_by_fixture_meta(fixture_id: int, bookmaker_id: int | None = None):
        assert fixture_id == 12001
        assert bookmaker_id == TARGET_BOOKMAKER_ID
        return {
            "payload": {
                "response": [
                    {
                        "fixture": {"id": 12001},
                        "bookmakers": [
                            {
                                "id": 11,
                                "name": "1xBet",
                                "bets": [
                                    {
                                        "id": 1,
                                        "name": "Variable Match Winner Name",
                                        "values": [
                                            {"value": " Team   A ", "odd": "1.90"},
                                            {"value": "X", "odd": "3.20"},
                                            {"value": "Team B", "odd": "4.10"},
                                        ],
                                    },
                                    {
                                        "id": 8,
                                        "name": "Variable BTTS Name",
                                        "values": [
                                            {"value": " Yes ", "odd": "1.80"},
                                            {"value": "No", "odd": "2.00"},
                                        ],
                                    },
                                ],
                            }
                        ],
                    }
                ]
            },
            "api_error": None,
            "api_calls": 1,
            "rate_limited": False,
        }

    monkeypatch.setattr(
        api_football_service,
        "fetch_odds_by_fixture_meta",
        fake_fetch_odds_by_fixture_meta,
    )

    response = await api_client.post(
        "/papertrade/sync-odds",
        json={
            "fixture_ids": [12001],
            "captured_at_utc": "2026-02-07T10:00:00Z",
            "is_closing": True,
            "source": "api_football",
        },
        headers=headers,
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["requested"] == 1
    assert data["processed"] == 1
    assert data["inserted"] == 5
    assert data["errors"] == []

    with sqlite3.connect(db_path) as conn:
        total = conn.execute("SELECT COUNT(*) FROM odds_snapshots WHERE fixture_id = ?", (12001,)).fetchone()[0]
        assert total == 5

        row = conn.execute(
            """
            SELECT selection_key, provider_selection, bookmaker_id, bookmaker_name, is_closing
            FROM odds_snapshots
            WHERE fixture_id = ? AND market_id = ? AND selection_key = ?
            """,
            (12001, 1, "home"),
        ).fetchone()
        assert row is not None
        assert row[0] == "home"
        assert row[1] == "Team A"
        assert row[2] == 11
        assert row[3] == "1xBet"
        assert row[4] == 1


@pytest.mark.anyio
async def test_sync_odds_requires_admin(monkeypatch, tmp_path, api_client):
    db_path = tmp_path / "papertrade_sync_odds_requires_admin.db"
    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    monkeypatch.setenv("API_FOOTBALL_KEY", "fake-key")
    token = _register_and_login_token(monkeypatch, admin=False)
    headers = {"Authorization": f"Bearer {token}"}

    response = await api_client.post(
        "/papertrade/sync-odds",
        json={"fixture_ids": [12001]},
        headers=headers,
    )
    assert response.status_code == 403, response.text
    assert response.json()["detail"] == "Requiere permisos de administrador"


@pytest.mark.anyio
async def test_sync_odds_db_path_guard_returns_503_without_creating_file(monkeypatch, tmp_path, api_client):
    db_path = tmp_path / "papertrade_sync_odds_missing.db"
    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    monkeypatch.setenv("API_FOOTBALL_KEY", "fake-key")
    token = _register_and_login_token(monkeypatch)
    headers = {"Authorization": f"Bearer {token}"}

    calls = {"count": 0}

    def fake_fetch_odds_by_fixture_meta(fixture_id: int, bookmaker_id: int | None = None):
        calls["count"] += 1
        return {"payload": {"response": []}, "api_error": None}

    monkeypatch.setattr(
        api_football_service,
        "fetch_odds_by_fixture_meta",
        fake_fetch_odds_by_fixture_meta,
    )

    response = await api_client.post(
        "/papertrade/sync-odds",
        json={"fixture_ids": [13001]},
        headers=headers,
    )
    assert response.status_code == 503, response.text
    assert not db_path.exists()
    assert calls["count"] == 0


@pytest.mark.anyio
async def test_sync_odds_partial_error_is_reported_and_successful_fixture_is_persisted(
    monkeypatch,
    tmp_path,
    api_client,
):
    db_path = tmp_path / "papertrade_sync_odds_partial.db"
    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    monkeypatch.setenv("API_FOOTBALL_KEY", "fake-key")
    token = _register_and_login_token(monkeypatch)
    headers = {"Authorization": f"Bearer {token}"}

    with sqlite3.connect(db_path) as conn:
        _create_fixture_teams_schema(conn)
        conn.executemany(
            "INSERT INTO fixtures_results (fixture_id, home_team, away_team) VALUES (?, ?, ?)",
            [
                (14001, "Home 1", "Away 1"),
                (14002, "Home 2", "Away 2"),
            ],
        )
        conn.commit()

    def fake_fetch_odds_by_fixture_meta(fixture_id: int, bookmaker_id: int | None = None):
        assert bookmaker_id == TARGET_BOOKMAKER_ID
        if fixture_id == 14002:
            return {
                "payload": {"response": []},
                "api_error": {"reason": "provider_failure", "detail": "fixture unavailable"},
            }
        return {
            "payload": {
                "response": [
                    {
                        "fixture": {"id": 14001},
                        "bookmakers": [
                            {
                                "id": 11,
                                "name": "1xBet",
                                "bets": [
                                    {
                                        "id": 8,
                                        "name": "Variable BTTS Name",
                                        "values": [
                                            {"value": "Yes", "odd": "1.70"},
                                            {"value": "No", "odd": "2.10"},
                                        ],
                                    }
                                ],
                            }
                        ],
                    }
                ]
            },
            "api_error": None,
            "api_calls": 1,
            "rate_limited": False,
        }

    monkeypatch.setattr(
        api_football_service,
        "fetch_odds_by_fixture_meta",
        fake_fetch_odds_by_fixture_meta,
    )

    response = await api_client.post(
        "/papertrade/sync-odds",
        json={
            "fixture_ids": [14001, 14002],
            "captured_at_utc": "2026-02-07T12:00:00Z",
            "source": "api_football",
        },
        headers=headers,
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["requested"] == 2
    assert data["processed"] == 1
    assert data["inserted"] == 2
    assert len(data["errors"]) == 1
    assert data["errors"][0]["fixture_id"] == 14002

    with sqlite3.connect(db_path) as conn:
        rows = conn.execute(
            "SELECT fixture_id, market_id, selection_key FROM odds_snapshots ORDER BY fixture_id, selection_key",
        ).fetchall()
    assert rows == [
        (14001, 8, "no"),
        (14001, 8, "yes"),
    ]


@pytest.mark.anyio
async def test_sync_odds_reports_incompatible_fixture_ids_before_provider_call(
    monkeypatch,
    tmp_path,
    api_client,
):
    db_path = tmp_path / "papertrade_sync_odds_incompatible.db"
    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    monkeypatch.setenv("API_FOOTBALL_KEY", "fake-key")
    token = _register_and_login_token(monkeypatch)
    headers = {"Authorization": f"Bearer {token}"}

    with sqlite3.connect(db_path) as conn:
        _create_fixture_teams_schema(conn)
        conn.execute(
            "INSERT INTO fixtures_results (fixture_id, home_team, away_team) VALUES (?, ?, ?)",
            (1234567890123, "Long Home", "Long Away"),
        )
        conn.commit()

    calls = {"count": 0}

    def fake_fetch_odds_by_fixture_meta(fixture_id: int, bookmaker_id: int | None = None):
        calls["count"] += 1
        return {"payload": {"response": []}, "api_error": None}

    monkeypatch.setattr(
        api_football_service,
        "fetch_odds_by_fixture_meta",
        fake_fetch_odds_by_fixture_meta,
    )

    response = await api_client.post(
        "/papertrade/sync-odds",
        json={
            "fixture_ids": [1234567890123],
            "captured_at_utc": "2026-02-07T12:00:00Z",
            "source": "api_football",
        },
        headers=headers,
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert calls["count"] == 0
    assert data["requested"] == 1
    assert data["eligible"] == 0
    assert data["processed"] == 0
    assert data["incompatible_fixture_ids_count"] == 1
    assert data["incompatible_fixture_ids"] == [1234567890123]
    assert data["remote_error_count"] == 0
    assert data["local_error_count"] == 0
    assert data["provider_fixture_id_constraint"] == "fixture_id_digits <= 10"
    assert len(data["errors"]) == 1
    assert data["errors"][0]["fixture_id"] == 1234567890123
    assert data["errors"][0]["error"]["reason"] == "incompatible_fixture_id"


@pytest.mark.anyio
async def test_sync_odds_rejects_non_target_bookmaker_without_calling_provider(monkeypatch, tmp_path, api_client):
    db_path = tmp_path / "papertrade_sync_odds_wrong_bookmaker.db"
    monkeypatch.setenv("DATABASE_PATH", str(db_path))

    # Ensure DB path exists to reach request-level bookmaker validation.
    with sqlite3.connect(db_path) as conn:
        _create_fixture_teams_schema(conn)

    token = _register_and_login_token(monkeypatch)
    headers = {"Authorization": f"Bearer {token}"}
    calls = {"count": 0}

    def fake_fetch_odds_by_fixture_meta(fixture_id: int, bookmaker_id: int | None = None):
        calls["count"] += 1
        return {"payload": {"response": []}, "api_error": None}

    monkeypatch.setattr(
        api_football_service,
        "fetch_odds_by_fixture_meta",
        fake_fetch_odds_by_fixture_meta,
    )

    response = await api_client.post(
        "/papertrade/sync-odds",
        json={
            "fixture_ids": [12001],
            "bookmaker_id": 99,
            "source": "api_football",
        },
        headers=headers,
    )
    assert response.status_code == 422, response.text
    assert calls["count"] == 0


@pytest.mark.anyio
async def test_sync_odds_filters_payload_to_target_bookmaker_and_allowed_markets(monkeypatch, tmp_path, api_client):
    db_path = tmp_path / "papertrade_sync_odds_stage_b_filter.db"
    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    monkeypatch.setenv("API_FOOTBALL_KEY", "fake-key")
    token = _register_and_login_token(monkeypatch)
    headers = {"Authorization": f"Bearer {token}"}

    with sqlite3.connect(db_path) as conn:
        _create_fixture_teams_schema(conn)
        conn.execute(
            "INSERT INTO fixtures_results (fixture_id, home_team, away_team) VALUES (?, ?, ?)",
            (15001, "Alpha", "Beta"),
        )
        conn.commit()

    def fake_fetch_odds_by_fixture_meta(fixture_id: int, bookmaker_id: int | None = None):
        assert fixture_id == 15001
        assert bookmaker_id == TARGET_BOOKMAKER_ID
        return {
            "payload": {
                "response": [
                    {
                        "fixture": {"id": 15001},
                        "bookmakers": [
                            {
                                "id": 11,
                                "name": "1xBet",
                                "bets": [
                                    {
                                        "id": 8,
                                        "name": "BTTS",
                                        "values": [
                                            {"value": "Yes", "odd": "1.90"},
                                            {"value": "No", "odd": "1.95"},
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
                                        "name": "BTTS",
                                        "values": [
                                            {"value": "Yes", "odd": "1.80"},
                                            {"value": "No", "odd": "2.00"},
                                        ],
                                    }
                                ],
                            },
                        ],
                    }
                ]
            },
            "api_error": None,
            "api_calls": 1,
            "rate_limited": False,
        }

    monkeypatch.setattr(
        api_football_service,
        "fetch_odds_by_fixture_meta",
        fake_fetch_odds_by_fixture_meta,
    )

    response = await api_client.post(
        "/papertrade/sync-odds",
        json={
            "fixture_ids": [15001],
            "bookmaker_id": TARGET_BOOKMAKER_ID,
            "captured_at_utc": "2026-02-07T13:00:00Z",
            "source": "api_football",
        },
        headers=headers,
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["processed"] == 1
    assert data["inserted"] == 2
    assert data["errors"] == []

    with sqlite3.connect(db_path) as conn:
        rows = conn.execute(
            """
            SELECT bookmaker_id, market_id, selection_key
            FROM odds_snapshots
            WHERE fixture_id = ?
            ORDER BY bookmaker_id, market_id, selection_key
            """,
            (15001,),
        ).fetchall()
    assert rows == [
        (TARGET_BOOKMAKER_ID, 8, "no"),
        (TARGET_BOOKMAKER_ID, 8, "yes"),
    ]


@pytest.mark.anyio
async def test_sync_odds_all_out_of_scope_payload_succeeds_with_zero_inserts(monkeypatch, tmp_path, api_client):
    db_path = tmp_path / "papertrade_sync_odds_all_out_of_scope.db"
    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    monkeypatch.setenv("API_FOOTBALL_KEY", "fake-key")
    token = _register_and_login_token(monkeypatch)
    headers = {"Authorization": f"Bearer {token}"}

    with sqlite3.connect(db_path) as conn:
        _create_fixture_teams_schema(conn)
        conn.execute(
            "INSERT INTO fixtures_results (fixture_id, home_team, away_team) VALUES (?, ?, ?)",
            (16001, "Home", "Away"),
        )
        conn.commit()

    def fake_fetch_odds_by_fixture_meta(fixture_id: int, bookmaker_id: int | None = None):
        assert fixture_id == 16001
        assert bookmaker_id == TARGET_BOOKMAKER_ID
        return {
            "payload": {
                "response": [
                    {
                        "fixture": {"id": 16001},
                        "bookmakers": [
                            {
                                "id": 4,
                                "name": "Pinnacle",
                                "bets": [
                                    {
                                        "id": 8,
                                        "name": "BTTS",
                                        "values": [
                                            {"value": "Yes", "odd": "1.80"},
                                            {"value": "No", "odd": "2.00"},
                                        ],
                                    }
                                ],
                            },
                            {
                                "id": 11,
                                "name": "1xBet",
                                "bets": [
                                    {
                                        "id": 999,
                                        "name": "Unsupported Market",
                                        "values": [
                                            {"value": "Over 4.5", "odd": "1.70"},
                                            {"value": "Under 4.5", "odd": "2.20"},
                                        ],
                                    }
                                ],
                            },
                        ],
                    }
                ]
            },
            "api_error": None,
            "api_calls": 1,
            "rate_limited": False,
        }

    monkeypatch.setattr(
        api_football_service,
        "fetch_odds_by_fixture_meta",
        fake_fetch_odds_by_fixture_meta,
    )

    response = await api_client.post(
        "/papertrade/sync-odds",
        json={
            "fixture_ids": [16001],
            "bookmaker_id": TARGET_BOOKMAKER_ID,
            "captured_at_utc": "2026-02-07T14:00:00Z",
            "source": "api_football",
        },
        headers=headers,
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["processed"] == 1
    assert data["inserted"] == 0
    assert data["errors"] == []

    with sqlite3.connect(db_path) as conn:
        total = conn.execute("SELECT COUNT(*) FROM odds_snapshots WHERE fixture_id = ?", (16001,)).fetchone()[0]
    assert total == 0
