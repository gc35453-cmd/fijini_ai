from pathlib import Path
import os
import sys
import uuid

import pytest

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.append(str(BASE_DIR))


def _nuevo_email(sufijo: str) -> str:
    return f"admin_{sufijo}_{uuid.uuid4().hex}@example.com"


@pytest.fixture()
def admin_headers(client, monkeypatch) -> dict:
    email = _nuevo_email("system")
    password = "Pass12345"

    existing = os.getenv("ADMIN_EMAILS", "")
    monkeypatch.setenv("ADMIN_EMAILS", ",".join([v for v in [existing, email] if v]))

    resp_reg = client.post("/usuarios/registro", json={"email": email, "password": password})
    assert resp_reg.status_code == 200, resp_reg.text

    resp_login = client.post("/usuarios/login", data={"username": email, "password": password})
    assert resp_login.status_code == 200, resp_login.text

    token = resp_login.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


# -------------------------------------------------------------------
# GET /system/health
# -------------------------------------------------------------------


def test_system_health_ok(client):
    """
    Debe devolver el estado de salud del sistema con estructura correcta.
    """
    resp = client.get("/system/health")
    assert resp.status_code == 200, resp.text

    data = resp.json()

    assert "status" in data
    assert data["status"] in ("ok", "degraded")

    assert data.get("version") == "2.0.0"

    db_info = data.get("database")
    assert isinstance(db_info, dict)
    assert db_info.get("status") in ("connected", "error")
    assert "info" in db_info

    analysis_info = data.get("analysis")
    assert isinstance(analysis_info, dict)
    assert analysis_info.get("status") in ("operational", "error")
    assert "info" in analysis_info

    # Backward compat alias (temporary — remove when ai_engine is fully deprecated)
    ai_info = data.get("ai_engine")
    assert isinstance(ai_info, dict)
    assert ai_info == analysis_info

    assert "timestamp" in data
    assert isinstance(data["timestamp"], str)


# -------------------------------------------------------------------
# GET /system/info
# -------------------------------------------------------------------


def test_system_info_ok(client):
    """
    Debe devolver información general del sistema y estadísticas.
    """
    resp = client.get("/system/info")
    assert resp.status_code == 200, resp.text

    data = resp.json()

    if "error" in data:
        assert "detalle" in data
        return

    assert data.get("sistema") == "Fijini.ai"
    assert data.get("version") == "2.0.0"
    assert "descripcion" in data

    stats = data.get("estadisticas")
    assert isinstance(stats, dict)
    assert "analisis_realizados" in stats
    assert "partidos_registrados" in stats
    assert "usuarios" in stats
    assert "guardrails_recomendaciones" in stats

    assert isinstance(stats["analisis_realizados"], int)
    assert isinstance(stats["partidos_registrados"], int)
    assert isinstance(stats["usuarios"], int)
    assert isinstance(stats["guardrails_recomendaciones"], dict)

    ultimo = data.get("ultimo_analisis")
    if ultimo is not None:
        assert isinstance(ultimo, dict)
        assert "fecha" in ultimo
        assert "partido" in ultimo
        assert isinstance(ultimo["fecha"], str)
        assert isinstance(ultimo["partido"], str)

    assert "timestamp" in data
    assert isinstance(data["timestamp"], str)


# -------------------------------------------------------------------
# GET /system/db/tables
# -------------------------------------------------------------------


def test_system_db_tables_requiere_auth(client):
    resp = client.get("/system/db/tables")
    assert resp.status_code == 401, resp.text


def test_system_db_tables_ok(client, admin_headers):
    """
    Debe listar las tablas de la BD con su cantidad de registros.
    """
    resp = client.get("/system/db/tables", headers=admin_headers)
    assert resp.status_code == 200, resp.text

    data = resp.json()

    if "error" in data:
        assert "detalle" in data
        return

    assert "total_tablas" in data
    assert "tablas" in data

    tablas = data["tablas"]
    assert isinstance(tablas, list)
    assert data["total_tablas"] == len(tablas)

    for t in tablas:
        assert "table" in t
        assert "registros" in t
        assert isinstance(t["registros"], (int, str))
