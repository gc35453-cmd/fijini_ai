from pathlib import Path
import sys
import uuid
import os
import sqlite3
from datetime import datetime, timedelta, timezone

import fastapi.concurrency
import fastapi.dependencies.utils
import fastapi.routing
import httpx
import pytest
import starlette.concurrency
import starlette.routing

BASE_DIR = Path(__file__).resolve().parents[1]
sys.path.append(str(BASE_DIR))

from backend import database  # noqa: E402
from backend.main import app  # noqa: E402

pytestmark = pytest.mark.anyio


@pytest.fixture()
def anyio_backend():
    return "asyncio"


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


def _nuevo_email(sufijo: str) -> str:
    return f"test_{sufijo}_{uuid.uuid4().hex}@example.com"


def _operating_day_iso(day_offset: int = 0) -> str:
    return (datetime.now(timezone.utc).date() + timedelta(days=day_offset)).isoformat()


def _kickoff_iso_for_operating_day(day_offset: int = 0, *, hour_utc: int = 12) -> str:
    day = datetime.now(timezone.utc).date() + timedelta(days=day_offset)
    kickoff = datetime(
        year=day.year,
        month=day.month,
        day=day.day,
        hour=hour_utc,
        minute=0,
        second=0,
        tzinfo=timezone.utc,
    )
    return kickoff.isoformat()


def _kickoff_iso_same_operating_day(*, minimum_minutes_ahead: int = 5) -> str:
    now_utc = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    candidate = now_utc + timedelta(minutes=max(1, minimum_minutes_ahead))
    if candidate.date() == now_utc.date():
        return candidate.isoformat()
    day_end = datetime(
        year=now_utc.year,
        month=now_utc.month,
        day=now_utc.day,
        hour=23,
        minute=59,
        second=0,
        tzinfo=timezone.utc,
    )
    if day_end > now_utc:
        return day_end.isoformat()
    return candidate.isoformat()


def _kickoff_iso_started_today() -> str:
    now_utc = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    candidate = now_utc - timedelta(hours=2)
    day_start = datetime(
        year=now_utc.year,
        month=now_utc.month,
        day=now_utc.day,
        hour=0,
        minute=1,
        second=0,
        tzinfo=timezone.utc,
    )
    if candidate.date() != now_utc.date() or candidate < day_start:
        candidate = day_start
    return candidate.isoformat()


@pytest.fixture()
async def auth_headers(api_client) -> dict:
    email = _nuevo_email("partidos")
    password = "Pass12345"

    resp_reg = await api_client.post("/usuarios/registro", json={"email": email, "password": password})
    assert resp_reg.status_code == 200, resp_reg.text

    resp_login = await api_client.post("/usuarios/login", data={"username": email, "password": password})
    assert resp_login.status_code == 200, resp_login.text

    token = resp_login.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
async def admin_headers(api_client, monkeypatch) -> dict:
    email = _nuevo_email("partidos_admin_read")
    password = "Pass12345"

    existing = os.getenv("ADMIN_EMAILS", "")
    monkeypatch.setenv("ADMIN_EMAILS", ",".join([v for v in [existing, email] if v]))

    resp_reg = await api_client.post("/usuarios/registro", json={"email": email, "password": password})
    assert resp_reg.status_code == 200, resp_reg.text

    resp_login = await api_client.post("/usuarios/login", data={"username": email, "password": password})
    assert resp_login.status_code == 200, resp_login.text

    token = resp_login.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


async def _crear_partido_admin(
    api_client,
    admin_headers: dict,
    suffix: str = "READ",
    fecha_iso: str | None = None,
):
    if not fecha_iso:
        fecha_iso = _kickoff_iso_same_operating_day(minimum_minutes_ahead=5)

    match_id = f"READ-MATCH-{suffix}-{uuid.uuid4().hex}"
    payload = {
        "match_id": match_id,
        "equipo_local": "Local Read Test",
        "equipo_visitante": "Visitante Read Test",
        "liga": "Liga Read Test",
        "fecha": fecha_iso,
        "stats_local": {"goles_promedio": 1.5, "posesion": 55},
        "stats_visitante": {"goles_promedio": 1.1, "posesion": 45},
    }
    resp = await api_client.post("/partidos-admin/partidos", json=payload, headers=admin_headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


def _seed_fixture_result_row_for_bundesliga(
    *,
    kickoff_utc: str | None = None,
    status: str = "NS",
    home_team: str = "Sync Home",
    away_team: str = "Sync Away",
):
    from backend import database

    conn = sqlite3.connect(database.DATABASE_PATH)
    try:
        kickoff_utc = kickoff_utc or _kickoff_iso_for_operating_day(0, hour_utc=12)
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
        fixture_id = int(uuid.uuid4().int % 10_000_000_000)
        conn.execute(
            """
            INSERT INTO fixtures_results (
                fixture_id,
                league_id,
                season,
                kickoff_utc,
                home_team,
                away_team,
                status,
                goals_home,
                goals_away,
                updated_at_utc
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                fixture_id,
                78,
                2025,
                kickoff_utc,
                str(home_team),
                str(away_team),
                str(status),
                None,
                None,
                datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
            ),
        )
        conn.commit()
        return fixture_id
    finally:
        conn.close()


def _payload_base(
    equipo_local: str = "Equipo Local Partidos Test",
    equipo_visitante: str = "Equipo Visitante Partidos Test",
):
    """
    Construye un payload base para POST /partidos/analizar.
    """
    return {
        "equipo_local": equipo_local,
        "equipo_visitante": equipo_visitante,
    }


def _seed_analisis_for_partido(
    partido_id: int,
    equipo_local: str,
    equipo_visitante: str,
    *,
    fecha_analisis_iso: str | None = None,
):
    from backend import database

    if not fecha_analisis_iso:
        fecha_analisis_iso = datetime.now(timezone.utc).isoformat()

    conn = sqlite3.connect(database.DATABASE_PATH)
    try:
        conn.execute(
            """
            INSERT INTO analisis (
                partido_id,
                equipo_local,
                equipo_visitante,
                probabilidad_local,
                probabilidad_empate,
                probabilidad_visitante,
                confianza,
                kelly_stake,
                recomendacion,
                stats_local,
                stats_visitante,
                kelly_json,
                fecha_analisis
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                int(partido_id),
                equipo_local,
                equipo_visitante,
                0.75,
                0.15,
                0.10,
                0.88,
                0.01,
                "local",
                "{}",
                "{}",
                "{}",
                fecha_analisis_iso,
            ),
        )
        conn.commit()
    finally:
        conn.close()


# --------------------------------------------------------------------
# Tests para GET /partidos y GET /partidos/{id}
# --------------------------------------------------------------------


async def test_listar_partidos_requiere_auth(api_client):
    resp = await api_client.get("/partidos")
    assert resp.status_code == 401, resp.text


async def test_listar_partidos_ok_para_usuario_autenticado(api_client, auth_headers, admin_headers):
    creado = await _crear_partido_admin(api_client, admin_headers, suffix="LIST")

    resp = await api_client.get("/partidos", headers=auth_headers)
    assert resp.status_code == 200, resp.text

    data = resp.json()
    assert isinstance(data, list)
    ids = [item["id"] for item in data]
    assert creado["id"] in ids


async def test_listar_partidos_filtra_por_liga(api_client, auth_headers, admin_headers):
    await _crear_partido_admin(api_client, admin_headers, suffix="LIGA_A")
    resp_extra = await api_client.post(
        "/partidos-admin/partidos",
        json={
            "match_id": f"READ-MATCH-LIGA-B-{uuid.uuid4().hex}",
            "equipo_local": "Otro Local",
            "equipo_visitante": "Otro Visitante",
            "liga": "Otra Liga Test",
        },
        headers=admin_headers,
    )
    assert resp_extra.status_code == 200, resp_extra.text

    resp = await api_client.get("/partidos", params={"liga": "Liga Read Test"}, headers=auth_headers)
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert len(data) >= 1
    assert all("Liga Read Test" in (item.get("liga") or "") for item in data)


async def test_listar_ligas_disponibles_ok(api_client, auth_headers, admin_headers):
    await _crear_partido_admin(api_client, admin_headers, suffix="LIGAS")

    resp = await api_client.get("/partidos/ligas", headers=auth_headers)
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert isinstance(data, list)
    assert "Liga Read Test" in data


async def test_listar_partidos_bundesliga_sync_desde_fixtures_results(api_client, auth_headers):
    fixture_id = _seed_fixture_result_row_for_bundesliga()

    resp = await api_client.get("/partidos", params={"liga": "Bundesliga"}, headers=auth_headers)
    assert resp.status_code == 200, resp.text

    data = resp.json()
    assert isinstance(data, list)
    assert any(str(item.get("match_id")) == str(fixture_id) for item in data)
    assert any((item.get("liga") or "").lower().find("bundesliga") >= 0 for item in data)


async def test_listar_partidos_por_defecto_filtra_hoy_operativo_utc(api_client, auth_headers, admin_headers):
    fecha_hoy = _kickoff_iso_for_operating_day(0, hour_utc=12)
    fecha_manana = _kickoff_iso_for_operating_day(1, hour_utc=12)

    partido_hoy = await _crear_partido_admin(
        api_client,
        admin_headers,
        suffix="HOY_OPERATIVO",
        fecha_iso=fecha_hoy,
    )
    partido_manana = await _crear_partido_admin(
        api_client,
        admin_headers,
        suffix="MANANA_OPERATIVO",
        fecha_iso=fecha_manana,
    )

    resp_default = await api_client.get("/partidos", headers=auth_headers)
    assert resp_default.status_code == 200, resp_default.text
    ids_default = {int(item["id"]) for item in resp_default.json()}
    assert int(partido_hoy["id"]) in ids_default
    assert int(partido_manana["id"]) not in ids_default

    fecha_manana_operativa = _operating_day_iso(1)
    resp_manana = await api_client.get(
        "/partidos",
        params={"fecha_operativa": fecha_manana_operativa},
        headers=auth_headers,
    )
    assert resp_manana.status_code == 200, resp_manana.text
    ids_manana = {int(item["id"]) for item in resp_manana.json()}
    assert int(partido_manana["id"]) in ids_manana
    assert int(partido_hoy["id"]) not in ids_manana


async def test_listar_partidos_excluye_sin_kickoff_valido(api_client, auth_headers, admin_headers):
    partido_valido = await _crear_partido_admin(api_client, admin_headers, suffix="WITH_KICKOFF")

    resp_sin_fecha = await api_client.post(
        "/partidos-admin/partidos",
        json={
            "match_id": f"READ-MATCH-NO-KICKOFF-{uuid.uuid4().hex}",
            "equipo_local": "Sin Fecha Local",
            "equipo_visitante": "Sin Fecha Visitante",
            "liga": "Liga Read Test",
        },
        headers=admin_headers,
    )
    assert resp_sin_fecha.status_code == 200, resp_sin_fecha.text
    partido_sin_fecha = resp_sin_fecha.json()

    resp = await api_client.get("/partidos", headers=auth_headers)
    assert resp.status_code == 200, resp.text
    ids = {int(item["id"]) for item in resp.json()}
    assert int(partido_valido["id"]) in ids
    assert int(partido_sin_fecha["id"]) not in ids


async def test_listar_partidos_expone_estado_oficial_desde_backend(api_client, auth_headers, admin_headers):
    kickoff_utc = _kickoff_iso_for_operating_day(0, hour_utc=14)
    fixture_id = _seed_fixture_result_row_for_bundesliga(
        kickoff_utc=kickoff_utc,
        status="1H",
        home_team="Estado Oficial Local",
        away_team="Estado Oficial Visitante",
    )

    resp_crear = await api_client.post(
        "/partidos-admin/partidos",
        json={
            "match_id": str(fixture_id),
            "equipo_local": "Estado Oficial Local",
            "equipo_visitante": "Estado Oficial Visitante",
            "liga": "Bundesliga",
            "fecha": kickoff_utc,
        },
        headers=admin_headers,
    )
    assert resp_crear.status_code == 200, resp_crear.text
    partido = resp_crear.json()

    resp = await api_client.get("/partidos", params={"liga": "Bundesliga"}, headers=auth_headers)
    assert resp.status_code == 200, resp.text
    data = resp.json()
    target = next((item for item in data if int(item["id"]) == int(partido["id"])), None)
    assert target is not None
    assert target["provider_status"] == "1H"
    assert target["status_category"] == "LIVE"
    assert isinstance(target.get("kickoff_utc"), str)
    assert target["kickoff_utc"].endswith("Z")
    assert target.get("operating_day_utc") == kickoff_utc[:10]


async def test_listar_partidos_mapea_estados_no_estandar(api_client, auth_headers, admin_headers):
    kickoff_utc = _kickoff_iso_for_operating_day(0, hour_utc=15)
    expectations = [
        ("PST", "POSTPONED"),
        ("SUSP", "SUSPENDED"),
        ("CANC", "CANCELLED"),
    ]

    fixture_ids: list[int] = []
    for status, _expected in expectations:
        fixture_id = _seed_fixture_result_row_for_bundesliga(
            kickoff_utc=kickoff_utc,
            status=status,
            home_team=f"NoStd {status} Local",
            away_team=f"NoStd {status} Visitante",
        )
        fixture_ids.append(fixture_id)
        resp_crear = await api_client.post(
            "/partidos-admin/partidos",
            json={
                "match_id": str(fixture_id),
                "equipo_local": f"NoStd {status} Local",
                "equipo_visitante": f"NoStd {status} Visitante",
                "liga": "Bundesliga",
                "fecha": kickoff_utc,
            },
            headers=admin_headers,
        )
        assert resp_crear.status_code == 200, resp_crear.text

    resp = await api_client.get("/partidos", params={"liga": "Bundesliga"}, headers=auth_headers)
    assert resp.status_code == 200, resp.text
    by_match_id = {str(item.get("match_id")): item for item in resp.json()}

    for (status, expected_category), fixture_id in zip(expectations, fixture_ids):
        target = by_match_id.get(str(fixture_id))
        assert target is not None
        assert target["provider_status"] == status
        assert target["status_category"] == expected_category


async def test_recomendaciones_partido_sin_analisis_no_simuladas(api_client, auth_headers, admin_headers):
    creado = await _crear_partido_admin(api_client, admin_headers, suffix="RECS_EMPTY")

    resp = await api_client.get(
        f"/partidos/{creado['id']}/recomendaciones",
        params={"auto_preparar": "false"},
        headers=auth_headers,
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data == {"pro": [], "valor": [], "sonadoras": []}


async def test_recomendaciones_partido_incluye_partido_id(api_client, auth_headers, admin_headers):
    creado = await _crear_partido_admin(api_client, admin_headers, suffix="RECS_WITH_ANALISIS")
    _seed_analisis_for_partido(
        partido_id=creado["id"],
        equipo_local=creado["equipo_local"],
        equipo_visitante=creado["equipo_visitante"],
    )

    resp = await api_client.get(
        f"/partidos/{creado['id']}/recomendaciones",
        params={"auto_preparar": "false"},
        headers=auth_headers,
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()

    items = [*data.get("pro", []), *data.get("valor", []), *data.get("sonadoras", [])]
    assert len(items) >= 1
    assert any(int(item.get("partido_id")) == int(creado["id"]) for item in items)


async def test_recomendaciones_partido_fuera_de_fecha_operativa_devuelve_vacio(api_client, auth_headers, admin_headers):
    fecha_ayer = (datetime.now(timezone.utc) - timedelta(days=1)).replace(microsecond=0).isoformat()
    creado = await _crear_partido_admin(
        api_client,
        admin_headers,
        suffix="RECS_OUTSIDE_DAY",
        fecha_iso=fecha_ayer,
    )
    _seed_analisis_for_partido(
        partido_id=creado["id"],
        equipo_local=creado["equipo_local"],
        equipo_visitante=creado["equipo_visitante"],
    )

    resp = await api_client.get(
        f"/partidos/{creado['id']}/recomendaciones",
        params={"auto_preparar": "false"},
        headers=auth_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"pro": [], "valor": [], "sonadoras": []}


async def test_recomendaciones_partido_iniciado_hoy_devuelve_vacio(api_client, auth_headers, admin_headers):
    fecha_hace_dos_horas = _kickoff_iso_started_today()
    creado = await _crear_partido_admin(
        api_client,
        admin_headers,
        suffix="RECS_STARTED_TODAY",
        fecha_iso=fecha_hace_dos_horas,
    )
    _seed_analisis_for_partido(
        partido_id=creado["id"],
        equipo_local=creado["equipo_local"],
        equipo_visitante=creado["equipo_visitante"],
    )

    resp = await api_client.get(
        f"/partidos/{creado['id']}/recomendaciones",
        params={"auto_preparar": "false"},
        headers=auth_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"pro": [], "valor": [], "sonadoras": []}


async def test_recomendaciones_partido_analisis_stale_devuelve_vacio(api_client, auth_headers, admin_headers):
    creado = await _crear_partido_admin(api_client, admin_headers, suffix="RECS_STALE_ANALYSIS")
    fecha_analisis_stale = (datetime.now(timezone.utc) - timedelta(hours=10)).replace(microsecond=0).isoformat()
    _seed_analisis_for_partido(
        partido_id=creado["id"],
        equipo_local=creado["equipo_local"],
        equipo_visitante=creado["equipo_visitante"],
        fecha_analisis_iso=fecha_analisis_stale,
    )

    resp = await api_client.get(
        f"/partidos/{creado['id']}/recomendaciones",
        params={"auto_preparar": "false"},
        headers=auth_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"pro": [], "valor": [], "sonadoras": []}


async def test_recomendaciones_partido_rechaza_estricto_hoy_false(api_client, auth_headers, admin_headers):
    creado = await _crear_partido_admin(api_client, admin_headers, suffix="RECS_STRICT_REQUIRED")

    resp = await api_client.get(
        f"/partidos/{creado['id']}/recomendaciones",
        params={"estricto_hoy": "false"},
        headers=auth_headers,
    )
    assert resp.status_code == 422, resp.text
    assert "estricto_hoy=false" in str(resp.json().get("detail", ""))


async def test_recomendaciones_partido_rechaza_fecha_operativa_distinta_hoy(api_client, auth_headers, admin_headers):
    creado = await _crear_partido_admin(api_client, admin_headers, suffix="RECS_OPERATING_DAY_LOCK")
    _seed_analisis_for_partido(
        partido_id=creado["id"],
        equipo_local=creado["equipo_local"],
        equipo_visitante=creado["equipo_visitante"],
    )
    fecha_ayer = (datetime.now(timezone.utc) - timedelta(days=1)).date().isoformat()

    resp = await api_client.get(
        f"/partidos/{creado['id']}/recomendaciones",
        params={"auto_preparar": "false", "fecha_operativa": fecha_ayer},
        headers=auth_headers,
    )
    assert resp.status_code == 422, resp.text
    detail = str(resp.json().get("detail", ""))
    assert "fecha_operativa" in detail
    assert "fecha UTC actual" in detail


async def test_obtener_partido_por_id_ok_para_usuario_autenticado(api_client, auth_headers, admin_headers):
    creado = await _crear_partido_admin(api_client, admin_headers, suffix="DETAIL")

    resp = await api_client.get(f"/partidos/{creado['id']}", headers=auth_headers)
    assert resp.status_code == 200, resp.text

    data = resp.json()
    assert data["id"] == creado["id"]
    assert data["match_id"] == creado["match_id"]
    assert data["equipo_local"] == creado["equipo_local"]
    assert data["equipo_visitante"] == creado["equipo_visitante"]


async def test_obtener_partido_por_id_404_para_usuario_autenticado(api_client, auth_headers):
    resp = await api_client.get("/partidos/99999999", headers=auth_headers)
    assert resp.status_code == 404
    assert "Partido no encontrado" in resp.json()["detail"]


# --------------------------------------------------------------------
# Tests para POST /partidos/analizar
# --------------------------------------------------------------------


async def test_analizar_partido_requiere_auth(api_client):
    resp = await api_client.post("/partidos/analizar", json=_payload_base())
    assert resp.status_code == 401, resp.text


async def test_analizar_partido_ok_con_stats_en_request(monkeypatch, api_client, auth_headers):
    """
    Debe analizar un partido usando stats enviados en el request y
    devolver 200 con la estructura correcta.
    """

    def fake_analizar_partido_real(features, contexto=None):
        return {
            "prediccion": {
                "win_prob_local": 0.6,
                "draw_prob": 0.2,
                "win_prob_visitante": 0.2,
            },
            "confianza": 0.85,
            "kelly": {"1": 0.1, "X": 0.05, "2": 0.02},
        }

    monkeypatch.setattr(
        "backend.routers.partidos.analizar_partido_real",
        fake_analizar_partido_real,
    )

    payload = _payload_base()
    payload["stats_local"] = {
        "liga_id": 1,
        "goles_promedio": 2.0,
        "goles_contra_promedio": 0.5,
        "posesion": 60.0,
        "win_rate": 0.7,
        "tiros_promedio": 10.0,
        "form_factor": 0.9,
    }
    payload["stats_visitante"] = {
        "liga_id": 1,
        "goles_promedio": 1.2,
        "goles_contra_promedio": 1.1,
        "posesion": 40.0,
        "win_rate": 0.4,
        "tiros_promedio": 7.0,
        "form_factor": 0.3,
    }

    response = await api_client.post("/partidos/analizar", json=payload, headers=auth_headers)
    assert response.status_code == 200, response.text

    data = response.json()

    assert data["equipo_local"] == payload["equipo_local"]
    assert data["equipo_visitante"] == payload["equipo_visitante"]

    assert data["prediccion"]["win_prob_local"] == pytest.approx(0.6)
    assert data["prediccion"]["draw_prob"] == pytest.approx(0.2)
    assert data["prediccion"]["win_prob_visitante"] == pytest.approx(0.2)

    assert data["confianza"] == pytest.approx(0.85)

    assert "kelly" in data
    assert set(data["kelly"].keys()) == {"apuesta_sugerida", "amount", "ev", "recomendacion"}

    stats_local = data["stats_local"]
    assert stats_local["goles_promedio"] == pytest.approx(2.0)
    assert stats_local["goles_contra_promedio"] == pytest.approx(0.5)
    assert stats_local["posesion"] == pytest.approx(60.0)
    assert stats_local["win_rate"] == pytest.approx(0.7)
    assert stats_local["tiros_promedio"] == pytest.approx(10.0)
    assert stats_local["form_factor"] == pytest.approx(0.9)

    stats_visitante = data["stats_visitante"]
    assert stats_visitante["goles_promedio"] == pytest.approx(1.2)
    assert stats_visitante["goles_contra_promedio"] == pytest.approx(1.1)
    assert stats_visitante["posesion"] == pytest.approx(40.0)
    assert stats_visitante["win_rate"] == pytest.approx(0.4)
    assert stats_visitante["tiros_promedio"] == pytest.approx(7.0)
    assert stats_visitante["form_factor"] == pytest.approx(0.3)

    assert "timestamp" in data
    assert isinstance(data["timestamp"], str)


async def test_analizar_partido_ok_con_stats_por_defecto(monkeypatch, api_client, auth_headers):
    """
    Si no se envían stats_local ni stats_visitante y no hay partido en BD,
    debe usar los valores por defecto de _stats_default().
    """

    def fake_analizar_partido_real(features, contexto=None):
        return {
            "prediccion": {
                "win_prob_local": 0.5,
                "draw_prob": 0.25,
                "win_prob_visitante": 0.25,
            },
            "confianza": 0.7,
            "kelly": {},
        }

    monkeypatch.setattr(
        "backend.routers.partidos.analizar_partido_real",
        fake_analizar_partido_real,
    )

    payload = _payload_base()

    response = await api_client.post("/partidos/analizar", json=payload, headers=auth_headers)
    assert response.status_code == 200, response.text

    data = response.json()
    stats_local = data["stats_local"]
    stats_visitante = data["stats_visitante"]

    for stats in (stats_local, stats_visitante):
        assert stats["goles_promedio"] == pytest.approx(1.0)
        assert stats["goles_contra_promedio"] == pytest.approx(1.0)
        assert stats["posesion"] == pytest.approx(50.0)
        assert stats["win_rate"] == pytest.approx(0.5)
        assert stats["tiros_promedio"] == pytest.approx(8.0)
        assert stats["form_factor"] == pytest.approx(0.5)


async def test_analizar_partido_modelo_no_encontrado(monkeypatch, api_client, auth_headers):
    """
    Si analizar_partido_real lanza FileNotFoundError, el endpoint debe devolver 500
    con un mensaje claro indicando que hay que entrenar el modelo.
    """

    def fake_analizar_partido_real(features, contexto=None):
        raise FileNotFoundError("modelo_no_encontrado.joblib")

    monkeypatch.setattr(
        "backend.routers.partidos.analizar_partido_real",
        fake_analizar_partido_real,
    )

    payload = _payload_base()

    response = await api_client.post("/partidos/analizar", json=payload, headers=auth_headers)
    assert response.status_code == 500

    data = response.json()
    assert "detail" in data
    assert "El modelo IA no se encontró" in data["detail"]
