from pathlib import Path
import sys
import os
import uuid
from datetime import datetime

from fastapi.testclient import TestClient

# Aseguramos que la raíz del proyecto esté en sys.path
BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.append(str(BASE_DIR))

from backend.main import app  # noqa: E402

client = TestClient(app)

def _nuevo_email(sufijo: str) -> str:
    return f"admin_{sufijo}_{uuid.uuid4().hex}@example.com"


def _admin_headers() -> dict:
    email = _nuevo_email("partidos_admin")
    password = "Pass12345"

    # Agrega este email a la allowlist (sin pisar los existentes).
    existing = os.getenv("ADMIN_EMAILS", "")
    os.environ["ADMIN_EMAILS"] = ",".join([v for v in [existing, email] if v])

    resp_reg = client.post("/usuarios/registro", json={"email": email, "password": password})
    assert resp_reg.status_code == 200, resp_reg.text

    resp_login = client.post("/usuarios/login", data={"username": email, "password": password})
    assert resp_login.status_code == 200, resp_login.text

    token = resp_login.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


_ADMIN_HEADERS = None


def admin_headers() -> dict:
    global _ADMIN_HEADERS
    if _ADMIN_HEADERS is None:
        _ADMIN_HEADERS = _admin_headers()
    return _ADMIN_HEADERS


# -------------------------------------------------------------------
# Helpers
# -------------------------------------------------------------------


def _nuevo_match_id(sufijo: str) -> str:
    """
    Genera un match_id único para evitar colisiones con datos existentes.
    """
    return f"TEST-MATCH-{sufijo}-{uuid.uuid4().hex}"


def _payload_partido(match_id: str):
    """
    Construye un payload válido para POST /partidos-admin/partidos.
    """
    return {
        "match_id": match_id,
        "equipo_local": "Partido Admin Local",
        "equipo_visitante": "Partido Admin Visitante",
        "liga": "Liga Admin Test",
        # ISO 8601 para que Pydantic lo parsee como datetime
        "fecha": datetime(2025, 12, 31, 21, 0, 0).isoformat(),
        "stats_local": {
            "goles_promedio": 1.5,
            "goles_contra_promedio": 0.7,
            "posesion": 55.0,
        },
        "stats_visitante": {
            "goles_promedio": 1.1,
            "goles_contra_promedio": 1.3,
            "posesion": 45.0,
        },
    }


def _crear_partido_admin(sufijo: str = "BASE"):
    """
    Crea un partido vía POST /partidos-admin/partidos y devuelve el JSON.
    """
    match_id = _nuevo_match_id(sufijo)
    payload = _payload_partido(match_id)

    resp = client.post("/partidos-admin/partidos", json=payload, headers=admin_headers())
    assert resp.status_code == 200, resp.text

    data = resp.json()
    assert data["match_id"] == match_id
    return data


# -------------------------------------------------------------------
# TESTS: POST /partidos-admin/partidos
# -------------------------------------------------------------------


def test_crear_partido_admin_ok():
    """
    Debe crear un partido correctamente y devolver la estructura esperada.
    """
    match_id = _nuevo_match_id("CREAR")
    payload = _payload_partido(match_id)

    resp = client.post("/partidos-admin/partidos", json=payload, headers=admin_headers())
    assert resp.status_code == 200, resp.text

    data = resp.json()
    assert "id" in data
    assert data["match_id"] == match_id
    assert data["equipo_local"] == payload["equipo_local"]
    assert data["equipo_visitante"] == payload["equipo_visitante"]
    assert data["liga"] == payload["liga"]

    # stats_local / stats_visitante deben ser dicts y respetar lo enviado
    assert isinstance(data["stats_local"], dict)
    assert isinstance(data["stats_visitante"], dict)
    assert data["stats_local"]["goles_promedio"] == payload["stats_local"]["goles_promedio"]
    assert data["stats_visitante"]["goles_promedio"] == payload["stats_visitante"]["goles_promedio"]


def test_crear_partido_admin_match_id_duplicado():
    """
    Si se intenta crear un partido con match_id duplicado,
    debe devolver 409 'Ya existe un partido con ese match_id.'.
    """
    match_id = _nuevo_match_id("DUP")

    # Primer alta (OK)
    payload1 = _payload_partido(match_id)
    resp1 = client.post("/partidos-admin/partidos", json=payload1, headers=admin_headers())
    assert resp1.status_code == 200, resp1.text

    # Segundo alta con el mismo match_id → 409
    payload2 = _payload_partido(match_id)
    resp2 = client.post("/partidos-admin/partidos", json=payload2, headers=admin_headers())
    assert resp2.status_code == 409
    data2 = resp2.json()
    assert "Ya existe un partido con ese match_id" in data2["detail"]


# -------------------------------------------------------------------
# TESTS: GET /partidos-admin/partidos (listar)
# -------------------------------------------------------------------


def test_listar_partidos_admin_incluye_recien_creado():
    """
    GET /partidos-admin/partidos debe incluir el partido recién creado.
    """
    partido = _crear_partido_admin(sufijo="LISTAR")

    resp = client.get("/partidos-admin/partidos", headers=admin_headers())
    assert resp.status_code == 200, resp.text

    data = resp.json()
    assert isinstance(data, list)
    assert len(data) >= 1

    # Buscamos nuestro partido por match_id
    ids = [p["match_id"] for p in data]
    assert partido["match_id"] in ids


# -------------------------------------------------------------------
# TESTS: GET /partidos-admin/partidos/{id}
# -------------------------------------------------------------------


def test_obtener_partido_admin_por_id_ok():
    """
    GET /partidos-admin/partidos/{id} debe devolver el partido correcto.
    """
    partido = _crear_partido_admin(sufijo="DETALLE")
    partido_id = partido["id"]

    resp = client.get(f"/partidos-admin/partidos/{partido_id}", headers=admin_headers())
    assert resp.status_code == 200, resp.text

    data = resp.json()
    assert data["id"] == partido_id
    assert data["match_id"] == partido["match_id"]
    assert data["equipo_local"] == partido["equipo_local"]
    assert data["equipo_visitante"] == partido["equipo_visitante"]


def test_obtener_partido_admin_por_id_no_encontrado():
    """
    Si el ID no existe, debe devolver 404 'Partido no encontrado'.
    """
    resp = client.get("/partidos-admin/partidos/99999999", headers=admin_headers())
    assert resp.status_code == 404
    data = resp.json()
    assert "Partido no encontrado" in data["detail"]
