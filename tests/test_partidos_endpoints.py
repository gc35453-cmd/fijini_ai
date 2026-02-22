from pathlib import Path
import sys
import uuid
import os
import sqlite3
from datetime import datetime, timezone

import pytest

BASE_DIR = Path(__file__).resolve().parents[1]
sys.path.append(str(BASE_DIR))


def _nuevo_email(sufijo: str) -> str:
    return f"test_{sufijo}_{uuid.uuid4().hex}@example.com"


@pytest.fixture()
def auth_headers(client) -> dict:
    email = _nuevo_email("partidos")
    password = "Pass12345"

    resp_reg = client.post("/usuarios/registro", json={"email": email, "password": password})
    assert resp_reg.status_code == 200, resp_reg.text

    resp_login = client.post("/usuarios/login", data={"username": email, "password": password})
    assert resp_login.status_code == 200, resp_login.text

    token = resp_login.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def admin_headers(client, monkeypatch) -> dict:
    email = _nuevo_email("partidos_admin_read")
    password = "Pass12345"

    existing = os.getenv("ADMIN_EMAILS", "")
    monkeypatch.setenv("ADMIN_EMAILS", ",".join([v for v in [existing, email] if v]))

    resp_reg = client.post("/usuarios/registro", json={"email": email, "password": password})
    assert resp_reg.status_code == 200, resp_reg.text

    resp_login = client.post("/usuarios/login", data={"username": email, "password": password})
    assert resp_login.status_code == 200, resp_login.text

    token = resp_login.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _crear_partido_admin(client, admin_headers: dict, suffix: str = "READ"):
    match_id = f"READ-MATCH-{suffix}-{uuid.uuid4().hex}"
    payload = {
        "match_id": match_id,
        "equipo_local": "Local Read Test",
        "equipo_visitante": "Visitante Read Test",
        "liga": "Liga Read Test",
        "fecha": datetime(2025, 12, 31, 21, 0, 0).isoformat(),
        "stats_local": {"goles_promedio": 1.5, "posesion": 55},
        "stats_visitante": {"goles_promedio": 1.1, "posesion": 45},
    }
    resp = client.post("/partidos-admin/partidos", json=payload, headers=admin_headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


def _seed_fixture_result_row_for_bundesliga():
    from backend import database

    conn = sqlite3.connect(database.DATABASE_PATH)
    try:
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
                "2026-02-22T18:30:00+00:00",
                "Sync Home",
                "Sync Away",
                "NS",
                None,
                None,
                "2026-02-22T12:00:00Z",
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


def _seed_analisis_for_partido(partido_id: int, equipo_local: str, equipo_visitante: str):
    from backend import database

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
                datetime.now(timezone.utc).isoformat(),
            ),
        )
        conn.commit()
    finally:
        conn.close()


# --------------------------------------------------------------------
# Tests para GET /partidos y GET /partidos/{id}
# --------------------------------------------------------------------


def test_listar_partidos_requiere_auth(client):
    resp = client.get("/partidos")
    assert resp.status_code == 401, resp.text


def test_listar_partidos_ok_para_usuario_autenticado(client, auth_headers, admin_headers):
    creado = _crear_partido_admin(client, admin_headers, suffix="LIST")

    resp = client.get("/partidos", headers=auth_headers)
    assert resp.status_code == 200, resp.text

    data = resp.json()
    assert isinstance(data, list)
    ids = [item["id"] for item in data]
    assert creado["id"] in ids


def test_listar_partidos_filtra_por_liga(client, auth_headers, admin_headers):
    _crear_partido_admin(client, admin_headers, suffix="LIGA_A")
    resp_extra = client.post(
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

    resp = client.get("/partidos", params={"liga": "Liga Read Test"}, headers=auth_headers)
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert len(data) >= 1
    assert all("Liga Read Test" in (item.get("liga") or "") for item in data)


def test_listar_ligas_disponibles_ok(client, auth_headers, admin_headers):
    _crear_partido_admin(client, admin_headers, suffix="LIGAS")

    resp = client.get("/partidos/ligas", headers=auth_headers)
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert isinstance(data, list)
    assert "Liga Read Test" in data


def test_listar_partidos_bundesliga_sync_desde_fixtures_results(client, auth_headers):
    fixture_id = _seed_fixture_result_row_for_bundesliga()

    resp = client.get("/partidos", params={"liga": "Bundesliga"}, headers=auth_headers)
    assert resp.status_code == 200, resp.text

    data = resp.json()
    assert isinstance(data, list)
    assert any(str(item.get("match_id")) == str(fixture_id) for item in data)
    assert any((item.get("liga") or "").lower().find("bundesliga") >= 0 for item in data)


def test_recomendaciones_partido_sin_analisis_no_simuladas(client, auth_headers, admin_headers):
    creado = _crear_partido_admin(client, admin_headers, suffix="RECS_EMPTY")

    resp = client.get(
        f"/partidos/{creado['id']}/recomendaciones",
        params={"auto_preparar": "false"},
        headers=auth_headers,
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data == {"pro": [], "valor": [], "sonadoras": []}


def test_recomendaciones_partido_incluye_partido_id(client, auth_headers, admin_headers):
    creado = _crear_partido_admin(client, admin_headers, suffix="RECS_WITH_ANALISIS")
    _seed_analisis_for_partido(
        partido_id=creado["id"],
        equipo_local=creado["equipo_local"],
        equipo_visitante=creado["equipo_visitante"],
    )

    resp = client.get(
        f"/partidos/{creado['id']}/recomendaciones",
        params={"auto_preparar": "false"},
        headers=auth_headers,
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()

    items = [*data.get("pro", []), *data.get("valor", []), *data.get("sonadoras", [])]
    assert len(items) >= 1
    assert any(int(item.get("partido_id")) == int(creado["id"]) for item in items)


def test_obtener_partido_por_id_ok_para_usuario_autenticado(client, auth_headers, admin_headers):
    creado = _crear_partido_admin(client, admin_headers, suffix="DETAIL")

    resp = client.get(f"/partidos/{creado['id']}", headers=auth_headers)
    assert resp.status_code == 200, resp.text

    data = resp.json()
    assert data["id"] == creado["id"]
    assert data["match_id"] == creado["match_id"]
    assert data["equipo_local"] == creado["equipo_local"]
    assert data["equipo_visitante"] == creado["equipo_visitante"]


def test_obtener_partido_por_id_404_para_usuario_autenticado(client, auth_headers):
    resp = client.get("/partidos/99999999", headers=auth_headers)
    assert resp.status_code == 404
    assert "Partido no encontrado" in resp.json()["detail"]


# --------------------------------------------------------------------
# Tests para POST /partidos/analizar
# --------------------------------------------------------------------


def test_analizar_partido_requiere_auth(client):
    resp = client.post("/partidos/analizar", json=_payload_base())
    assert resp.status_code == 401, resp.text


def test_analizar_partido_ok_con_stats_en_request(monkeypatch, client, auth_headers):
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

    response = client.post("/partidos/analizar", json=payload, headers=auth_headers)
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


def test_analizar_partido_ok_con_stats_por_defecto(monkeypatch, client, auth_headers):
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

    response = client.post("/partidos/analizar", json=payload, headers=auth_headers)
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


def test_analizar_partido_modelo_no_encontrado(monkeypatch, client, auth_headers):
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

    response = client.post("/partidos/analizar", json=payload, headers=auth_headers)
    assert response.status_code == 500

    data = response.json()
    assert "detail" in data
    assert "El modelo IA no se encontró" in data["detail"]
