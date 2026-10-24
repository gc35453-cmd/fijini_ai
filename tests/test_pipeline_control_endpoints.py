from __future__ import annotations

import os
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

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
from backend.services import pipeline_runs_service  # noqa: E402


@pytest.fixture()
def anyio_backend():
    return "asyncio"


def _new_email(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex}@example.com"


def _register_and_login_token(monkeypatch, *, admin: bool) -> str:
    email = _new_email("pipeline_control")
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


@pytest.fixture(autouse=True)
def _reset_pipeline_runtime():
    pipeline_runs_service.stop_pipeline_scheduler()
    yield
    pipeline_runs_service.stop_pipeline_scheduler()
    pipeline_runs_service.wait_until_idle(timeout_seconds=5.0)


@pytest.fixture()
async def api_client(monkeypatch, isolated_database):
    monkeypatch.setenv("SECRET_KEY", "test-secret-key")
    monkeypatch.setenv("PIPELINE_SCHEDULER_ENABLED", "false")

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


async def _wait_run_status(
    api_client: httpx.AsyncClient,
    headers: dict[str, str],
    run_id: int,
    expected_status: str,
    attempts: int = 30,
) -> dict:
    for _ in range(attempts):
        run_resp = await api_client.get(f"/pipeline/runs/{run_id}", headers=headers)
        assert run_resp.status_code == 200, run_resp.text
        payload = run_resp.json()
        if payload["status"] == expected_status:
            return payload
    raise AssertionError(f"run_id={run_id} did not reach status={expected_status}")


@pytest.mark.anyio
async def test_pipeline_run_requires_admin(api_client, monkeypatch):
    user_token = _register_and_login_token(monkeypatch, admin=False)
    headers = {"Authorization": f"Bearer {user_token}"}

    resp = await api_client.post("/pipeline/runs", json={}, headers=headers)
    assert resp.status_code == 403, resp.text
    assert resp.json()["detail"] == "Requiere permisos de administrador"


@pytest.mark.anyio
async def test_pipeline_run_create_and_complete_success(api_client, monkeypatch):
    admin_token = _register_and_login_token(monkeypatch, admin=True)
    headers = {"Authorization": f"Bearer {admin_token}"}

    def _fake_process(run: dict) -> None:
        pipeline_runs_service._update_run_completion(  # type: ignore[attr-defined]
            run_id=int(run["id"]),
            status="success",
            summary={
                "run_id": int(run["id"]),
                "operating_day_utc": str(run["operating_day_utc"]),
                "dry_run": bool(run["dry_run"]),
                "success": True,
                "steps": [
                    {
                        "name": "fake_step",
                        "status": "success",
                        "details": {"ok": True},
                    }
                ],
            },
            logs=[{"ts": datetime.now(timezone.utc).isoformat(), "level": "info", "message": "fake"}],
            error_message=None,
        )

    monkeypatch.setattr(pipeline_runs_service, "_process_claimed_run", _fake_process)

    create_resp = await api_client.post("/pipeline/runs", json={"dry_run": True}, headers=headers)
    assert create_resp.status_code == 200, create_resp.text
    created = create_resp.json()
    assert created["status"] in {"pending", "running"}
    assert created["reused"] is False
    run_id = int(created["id"])

    finished = await _wait_run_status(api_client, headers, run_id, "success")
    assert finished["summary"]["success"] is True
    assert finished["error_message"] is None


@pytest.mark.anyio
async def test_pipeline_run_is_idempotent_for_same_operating_day_when_pending(api_client, monkeypatch):
    admin_token = _register_and_login_token(monkeypatch, admin=True)
    headers = {"Authorization": f"Bearer {admin_token}"}
    monkeypatch.setattr(pipeline_runs_service, "_start_worker_if_needed", lambda: None)

    operating_day = datetime.now(timezone.utc).date().isoformat()
    first_resp = await api_client.post(
        "/pipeline/runs",
        json={"operating_day_utc": operating_day, "dry_run": False},
        headers=headers,
    )
    assert first_resp.status_code == 200, first_resp.text
    first = first_resp.json()
    assert first["status"] == "pending"
    assert first["reused"] is False

    second_resp = await api_client.post(
        "/pipeline/runs",
        json={"operating_day_utc": operating_day, "dry_run": False},
        headers=headers,
    )
    assert second_resp.status_code == 200, second_resp.text
    second = second_resp.json()
    assert second["reused"] is True
    assert int(second["id"]) == int(first["id"])


@pytest.mark.anyio
async def test_pipeline_observability_reports_failed_last_run(api_client, monkeypatch):
    admin_token = _register_and_login_token(monkeypatch, admin=True)
    headers = {"Authorization": f"Bearer {admin_token}"}

    def _fake_failed_process(run: dict) -> None:
        pipeline_runs_service._update_run_completion(  # type: ignore[attr-defined]
            run_id=int(run["id"]),
            status="failed",
            summary={"run_id": int(run["id"]), "success": False},
            logs=[{"ts": datetime.now(timezone.utc).isoformat(), "level": "error", "message": "boom"}],
            error_message="boom",
        )

    monkeypatch.setattr(pipeline_runs_service, "_process_claimed_run", _fake_failed_process)

    create_resp = await api_client.post("/pipeline/runs", json={}, headers=headers)
    assert create_resp.status_code == 200, create_resp.text
    run_id = int(create_resp.json()["id"])
    await _wait_run_status(api_client, headers, run_id, "failed")

    obs_resp = await api_client.get("/pipeline/observability", headers=headers)
    assert obs_resp.status_code == 200, obs_resp.text
    payload = obs_resp.json()
    assert payload["failed_last_run"] is True
    assert int(payload["failed_runs_streak"]) >= 1
    assert isinstance(payload["matches_for_operating_day"], int)
    assert "latest_run_failed" in payload["alerts"]


@pytest.mark.anyio
async def test_pipeline_run_supports_warning_status(api_client, monkeypatch):
    admin_token = _register_and_login_token(monkeypatch, admin=True)
    headers = {"Authorization": f"Bearer {admin_token}"}

    def _fake_warning_process(run: dict) -> None:
        pipeline_runs_service._update_run_completion(  # type: ignore[attr-defined]
            run_id=int(run["id"]),
            status="warning",
            summary={
                "run_id": int(run["id"]),
                "success": True,
                "status": "warning",
                "degraded": True,
                "warning_step_count": 1,
                "steps": [
                    {
                        "name": "fake_step",
                        "status": "warning",
                        "details": {"bookmaker_11": {"status": "ok", "errors": [{"fixture_id": 1}]}},
                    }
                ],
            },
            logs=[{"ts": datetime.now(timezone.utc).isoformat(), "level": "warning", "message": "partial failure"}],
            error_message=None,
        )

    monkeypatch.setattr(pipeline_runs_service, "_process_claimed_run", _fake_warning_process)

    create_resp = await api_client.post("/pipeline/runs", json={"dry_run": True}, headers=headers)
    assert create_resp.status_code == 200, create_resp.text
    run_id = int(create_resp.json()["id"])

    finished = await _wait_run_status(api_client, headers, run_id, "warning")
    assert finished["summary"]["success"] is True
    assert finished["summary"]["degraded"] is True
    assert finished["summary"]["warning_step_count"] == 1
