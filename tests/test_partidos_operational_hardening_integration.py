from __future__ import annotations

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

from backend import database, schemas  # noqa: E402
from backend.main import app  # noqa: E402
from backend.routers import usuarios  # noqa: E402


def _operating_day_iso(day_offset: int = 0) -> str:
    base_day = datetime.now(timezone.utc).date() + timedelta(days=day_offset)
    return base_day.isoformat()


def _kickoff_iso_for_operating_day(day_offset: int = 0, *, hour_utc: int = 12) -> str:
    base_day = datetime.now(timezone.utc).date() + timedelta(days=day_offset)
    kickoff = datetime(
        year=base_day.year,
        month=base_day.month,
        day=base_day.day,
        hour=hour_utc,
        minute=0,
        second=0,
        tzinfo=timezone.utc,
    )
    return kickoff.isoformat()


@pytest.fixture()
def anyio_backend():
    return "asyncio"


def _new_email(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex}@example.com"


def _register_and_login_token(monkeypatch, *, admin: bool = False) -> str:
    email = _new_email("partidos_hardening")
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


def _ensure_fixtures_results_table(db_path: Path) -> None:
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS fixtures_results (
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
            )
            """
        )
        conn.commit()


def _insert_fixture_result(
    db_path: Path,
    *,
    fixture_id: int,
    kickoff_utc: str,
    status: str,
    home_team: str,
    away_team: str,
) -> None:
    with sqlite3.connect(db_path) as conn:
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
                str(home_team),
                str(away_team),
                str(status),
                None,
                None,
                datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
            ),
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
async def test_partidos_default_operating_day_utc_and_override(api_client, monkeypatch, isolated_database):
    user_token = _register_and_login_token(monkeypatch, admin=False)
    admin_token = _register_and_login_token(monkeypatch, admin=True)
    user_headers = {"Authorization": f"Bearer {user_token}"}
    admin_headers = {"Authorization": f"Bearer {admin_token}"}

    kickoff_today = _kickoff_iso_for_operating_day(0, hour_utc=12)
    kickoff_tomorrow = _kickoff_iso_for_operating_day(1, hour_utc=12)

    create_today = await api_client.post(
        "/partidos-admin/partidos",
        json={
            "match_id": f"partidos-today-{uuid.uuid4().hex}",
            "equipo_local": "Today Local",
            "equipo_visitante": "Today Away",
            "liga": "Liga Read Test",
            "fecha": kickoff_today,
        },
        headers=admin_headers,
    )
    assert create_today.status_code == 200, create_today.text
    partido_today = create_today.json()

    create_tomorrow = await api_client.post(
        "/partidos-admin/partidos",
        json={
            "match_id": f"partidos-tomorrow-{uuid.uuid4().hex}",
            "equipo_local": "Tomorrow Local",
            "equipo_visitante": "Tomorrow Away",
            "liga": "Liga Read Test",
            "fecha": kickoff_tomorrow,
        },
        headers=admin_headers,
    )
    assert create_tomorrow.status_code == 200, create_tomorrow.text
    partido_tomorrow = create_tomorrow.json()

    default_resp = await api_client.get("/partidos", headers=user_headers)
    assert default_resp.status_code == 200, default_resp.text
    ids_default = {int(item["id"]) for item in default_resp.json()}
    assert int(partido_today["id"]) in ids_default
    assert int(partido_tomorrow["id"]) not in ids_default

    tomorrow_operating_day = _operating_day_iso(1)
    tomorrow_resp = await api_client.get(
        "/partidos",
        params={"fecha_operativa": tomorrow_operating_day},
        headers=user_headers,
    )
    assert tomorrow_resp.status_code == 200, tomorrow_resp.text
    ids_tomorrow = {int(item["id"]) for item in tomorrow_resp.json()}
    assert int(partido_tomorrow["id"]) in ids_tomorrow
    assert int(partido_today["id"]) not in ids_tomorrow


@pytest.mark.anyio
async def test_partidos_excludes_rows_without_valid_kickoff(api_client, monkeypatch):
    user_token = _register_and_login_token(monkeypatch, admin=False)
    admin_token = _register_and_login_token(monkeypatch, admin=True)
    user_headers = {"Authorization": f"Bearer {user_token}"}
    admin_headers = {"Authorization": f"Bearer {admin_token}"}

    valid_create = await api_client.post(
        "/partidos-admin/partidos",
        json={
            "match_id": f"valid-kickoff-{uuid.uuid4().hex}",
            "equipo_local": "Valid Local",
            "equipo_visitante": "Valid Away",
            "liga": "Liga Read Test",
                "fecha": _kickoff_iso_for_operating_day(0, hour_utc=13),
        },
        headers=admin_headers,
    )
    assert valid_create.status_code == 200, valid_create.text
    partido_valid = valid_create.json()

    missing_create = await api_client.post(
        "/partidos-admin/partidos",
        json={
            "match_id": f"missing-kickoff-{uuid.uuid4().hex}",
            "equipo_local": "Missing Local",
            "equipo_visitante": "Missing Away",
            "liga": "Liga Read Test",
        },
        headers=admin_headers,
    )
    assert missing_create.status_code == 200, missing_create.text
    partido_missing = missing_create.json()

    resp = await api_client.get("/partidos", headers=user_headers)
    assert resp.status_code == 200, resp.text
    ids = {int(item["id"]) for item in resp.json()}
    assert int(partido_valid["id"]) in ids
    assert int(partido_missing["id"]) not in ids


@pytest.mark.anyio
async def test_partidos_uses_provider_status_without_ui_heuristics(api_client, monkeypatch, isolated_database):
    user_token = _register_and_login_token(monkeypatch, admin=False)
    admin_token = _register_and_login_token(monkeypatch, admin=True)
    user_headers = {"Authorization": f"Bearer {user_token}"}
    admin_headers = {"Authorization": f"Bearer {admin_token}"}

    db_path = Path(isolated_database)
    _ensure_fixtures_results_table(db_path)

    kickoff_utc = _kickoff_iso_for_operating_day(0, hour_utc=14)
    fixture_id = int(uuid.uuid4().int % 10_000_000_000)
    _insert_fixture_result(
        db_path,
        fixture_id=fixture_id,
        kickoff_utc=kickoff_utc,
        status="1H",
        home_team="Provider Local",
        away_team="Provider Away",
    )

    create_partido = await api_client.post(
        "/partidos-admin/partidos",
        json={
            "match_id": str(fixture_id),
            "equipo_local": "Provider Local",
            "equipo_visitante": "Provider Away",
            "liga": "Bundesliga",
            "fecha": kickoff_utc,
        },
        headers=admin_headers,
    )
    assert create_partido.status_code == 200, create_partido.text
    partido = create_partido.json()

    resp = await api_client.get("/partidos", params={"liga": "Bundesliga"}, headers=user_headers)
    assert resp.status_code == 200, resp.text
    data = resp.json()
    target = next((item for item in data if int(item["id"]) == int(partido["id"])), None)
    assert target is not None
    assert target["provider_status"] == "1H"
    assert target["status_category"] == "LIVE"
    assert str(target["kickoff_utc"]).endswith("Z")
    assert target["operating_day_utc"] == kickoff_utc[:10]


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("provider_status", "expected_category"),
    [
        ("PST", "POSTPONED"),
        ("SUSP", "SUSPENDED"),
        ("CANC", "CANCELLED"),
    ],
)
async def test_partidos_maps_non_standard_statuses(
    api_client,
    monkeypatch,
    isolated_database,
    provider_status: str,
    expected_category: str,
):
    user_token = _register_and_login_token(monkeypatch, admin=False)
    admin_token = _register_and_login_token(monkeypatch, admin=True)
    user_headers = {"Authorization": f"Bearer {user_token}"}
    admin_headers = {"Authorization": f"Bearer {admin_token}"}

    db_path = Path(isolated_database)
    _ensure_fixtures_results_table(db_path)

    kickoff_utc = _kickoff_iso_for_operating_day(0, hour_utc=15)
    fixture_id = int(uuid.uuid4().int % 10_000_000_000)
    local_name = f"{provider_status} Local"
    away_name = f"{provider_status} Away"
    _insert_fixture_result(
        db_path,
        fixture_id=fixture_id,
        kickoff_utc=kickoff_utc,
        status=provider_status,
        home_team=local_name,
        away_team=away_name,
    )

    create_partido = await api_client.post(
        "/partidos-admin/partidos",
        json={
            "match_id": str(fixture_id),
            "equipo_local": local_name,
            "equipo_visitante": away_name,
            "liga": "Bundesliga",
            "fecha": kickoff_utc,
        },
        headers=admin_headers,
    )
    assert create_partido.status_code == 200, create_partido.text

    resp = await api_client.get("/partidos", params={"liga": "Bundesliga"}, headers=user_headers)
    assert resp.status_code == 200, resp.text
    by_match_id = {str(item.get("match_id")): item for item in resp.json()}
    target = by_match_id.get(str(fixture_id))
    assert target is not None
    assert target["provider_status"] == provider_status
    assert target["status_category"] == expected_category
