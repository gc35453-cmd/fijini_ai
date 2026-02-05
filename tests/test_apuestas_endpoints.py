# tests/test_apuestas_endpoints.py

from pathlib import Path
import sys
import sqlite3
import uuid

from fastapi.testclient import TestClient

# --------------------------------------------------------------------
# Asegurar que el paquete `backend` sea importable
# --------------------------------------------------------------------

BASE_DIR = Path(__file__).resolve().parents[1]  # normalmente C:\Fijini_ai_web

# Caso 1: la carpeta `backend` está directamente en la raíz del repo:
#   C:\Fijini_ai_web\backend
if (BASE_DIR / "backend").exists():
    sys.path.insert(0, str(BASE_DIR))

# Caso 2: la estructura es C:\Fijini_ai_web\fijini_ai\backend
# (por si en tu repo real tenés esa carpeta intermedia)
elif (BASE_DIR / "fijini_ai" / "backend").exists():
    sys.path.insert(0, str(BASE_DIR / "fijini_ai"))

# Ahora sí debería poder importarse `backend.main`
from backend.main import app

# --------------------------------------------------------------------
# Configuración base: ruta a la BD y cliente de pruebas
# --------------------------------------------------------------------

DB_PATH = BASE_DIR / "database" / "fijini.db"
client = TestClient(app)

def _nuevo_email(sufijo: str) -> str:
    return f"test_{sufijo}_{uuid.uuid4().hex}@example.com"


def _auth_headers() -> dict:
    email = _nuevo_email("apuestas")
    password = "Pass12345"

    resp_reg = client.post("/usuarios/registro", json={"email": email, "password": password})
    assert resp_reg.status_code == 200, resp_reg.text

    resp_login = client.post("/usuarios/login", data={"username": email, "password": password})
    assert resp_login.status_code == 200, resp_login.text

    token = resp_login.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


_AUTH_HEADERS = None


def auth_headers() -> dict:
    global _AUTH_HEADERS
    if _AUTH_HEADERS is None:
        _AUTH_HEADERS = _auth_headers()
    return _AUTH_HEADERS


def crear_partido_test() -> int:
    """
    Crea un partido de prueba en la tabla 'partidos' y devuelve su id.

    Usamos un match_id único con uuid4 para no chocar con la UNIQUE constraint.
    """
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    match_id = f"TEST-MATCH-APUESTAS-{uuid.uuid4()}"

    cur.execute(
        """
        INSERT INTO partidos (match_id, equipo_local, equipo_visitante, fecha, liga, stats_local, stats_visitante)
        VALUES (?, ?, ?, ?, ?, ?, ?);
        """,
        (
            match_id,
            "Equipo Local Test",
            "Equipo Visitante Test",
            "2025-12-31 21:00:00",
            "Liga Test",
            None,
            None,
        ),
    )
    conn.commit()
    partido_id = cur.lastrowid
    conn.close()
    return partido_id

def crear_apuesta_test(
    usuario_id: int = 1,
    tipo: str = "1X2",
    monto: float = 1000.0,
) -> int:
    """
    Crea una apuesta de prueba usando el endpoint POST /apuestas
    y devuelve el id de la apuesta creada.
    """
    partido_id = crear_partido_test()

    payload = {
        "usuario_id": usuario_id,
        "partido_id": partido_id,
        "tipo": tipo,
        "monto": monto,
    }

    response = client.post("/apuestas", json=payload, headers=auth_headers())
    assert response.status_code == 201, response.text

    data = response.json()
    return data["id"]


# --------------------------------------------------------------------
# Tests para POST /apuestas
# --------------------------------------------------------------------

def test_crear_apuesta_ok():
    """
    Debe crear una apuesta cuando el partido existe.
    """
    partido_id = crear_partido_test()

    payload = {
        "usuario_id": 1,
        "partido_id": partido_id,
        "tipo": "1X2",
        "monto": 1000.0,
    }

    response = client.post("/apuestas", json=payload, headers=auth_headers())
    assert response.status_code == 201

    data = response.json()
    assert data["partido_id"] == partido_id
    assert data["usuario_id"] == 1
    assert data["tipo"] == "1X2"
    assert data["monto"] == 1000.0
    assert data["estado"] == "pendiente"
    assert "id" in data
    assert isinstance(data["id"], int)


def test_crear_apuesta_partido_inexistente():
    """
    Debe devolver 404 si el partido no existe.
    """
    # Elegimos un id muy grande para minimizar riesgo de colisión
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("SELECT COALESCE(MAX(id), 0) FROM partidos;")
    max_id = cur.fetchone()[0]
    conn.close()

    partido_invalido = max_id + 1000

    payload = {
        "usuario_id": 1,
        "partido_id": partido_invalido,
        "tipo": "1X2",
        "monto": 500.0,
    }

    response = client.post("/apuestas", json=payload, headers=auth_headers())
    assert response.status_code == 404

    data = response.json()
    assert "detail" in data
    assert "No existe partido" in data["detail"]

# --------------------------------------------------------------------
# Tests para GET /apuestas/historial con filtro por estado
# --------------------------------------------------------------------

def test_historial_filtrado_por_estado_ganada():
    """
    Debe devolver en el historial la apuesta marcada como 'ganada'
    cuando filtramos por estado=ganada.
    """
    apuesta_id = crear_apuesta_test(monto=600.0)

    # Cambiamos su estado a 'ganada'
    resp_patch = client.patch(
        f"/apuestas/{apuesta_id}",
        json={"estado": "ganada"},
        headers=auth_headers(),
    )
    assert resp_patch.status_code == 200

    # Ahora consultamos el historial filtrando por estado=ganada
    params = {
        "page": 1,
        "page_size": 50,
        "estado": "ganada",
    }
    response = client.get("/apuestas/historial", params=params, headers=auth_headers())
    assert response.status_code == 200

    data = response.json()
    assert "apuestas" in data
    assert data["page"] == 1

    # Debe existir al menos una apuesta con ese id y estado 'ganada'
    assert any(
        a["id"] == apuesta_id and a["estado"] == "ganada"
        for a in data["apuestas"]
    )


# --------------------------------------------------------------------
# Tests para GET /apuestas/recomendar
# --------------------------------------------------------------------

def test_recomendar_apuestas_ok():
    """
    Debe devolver una lista de apuestas recomendadas (simuladas).
    """
    params = {
        "cantidad": 2,
        "min_probabilidad": 0.5,
    }

    response = client.get("/apuestas/recomendar", params=params, headers=auth_headers())
    assert response.status_code == 200

    data = response.json()
    assert isinstance(data, list)
    assert len(data) <= 2

    # Verificamos estructura básica de ApuestaRecomendada
    for item in data:
        assert "id" in item
        assert "partido" in item
        assert "mercado" in item
        assert "pick" in item
        assert "probabilidad" in item
        assert "cuota" in item
        # campos opcionales
        assert "liga" in item
        assert "origen" in item

# --------------------------------------------------------------------
# Tests para GET /apuestas/{id}
# --------------------------------------------------------------------

def test_obtener_apuesta_por_id_ok():
    """
    Debe devolver 200 y la apuesta correcta cuando el id existe.
    """
    apuesta_id = crear_apuesta_test(monto=750.0)

    response = client.get(f"/apuestas/{apuesta_id}", headers=auth_headers())
    assert response.status_code == 200

    data = response.json()
    assert data["id"] == apuesta_id
    assert data["monto"] == 750.0
    assert data["estado"] == "pendiente"
    assert "partido_id" in data
    assert "usuario_id" in data


def test_obtener_apuesta_por_id_not_found():
    """
    Debe devolver 404 cuando la apuesta no existe.
    """
    # Elegimos un id grande para minimizar colisión
    response = client.get("/apuestas/9999999", headers=auth_headers())
    assert response.status_code == 404

    data = response.json()
    assert "detail" in data
    assert "Apuesta no encontrada" in data["detail"]


# --------------------------------------------------------------------
# Tests para PATCH /apuestas/{id} (actualizar estado)
# --------------------------------------------------------------------

def test_actualizar_estado_apuesta_ok():
    """
    Debe actualizar el estado de la apuesta a 'ganada'.
    """
    apuesta_id = crear_apuesta_test(monto=500.0)

    # Actualizamos el estado a 'ganada'
    patch_response = client.patch(
        f"/apuestas/{apuesta_id}",
        json={"estado": "ganada"},
        headers=auth_headers(),
    )
    assert patch_response.status_code == 200

    data = patch_response.json()
    assert data["id"] == apuesta_id
    assert data["estado"] == "ganada"

    # Verificamos con un GET que el estado quedó persistido
    get_response = client.get(f"/apuestas/{apuesta_id}", headers=auth_headers())
    assert get_response.status_code == 200
    data_get = get_response.json()
    assert data_get["estado"] == "ganada"


def test_historial_requiere_auth():
    """
    Sin token, /apuestas/historial debe responder 401.
    """
    resp = client.get("/apuestas/historial")
    assert resp.status_code == 401
