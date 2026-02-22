from pathlib import Path
import sqlite3
import sys
import uuid

import pytest

# --------------------------------------------------------------------
# Asegurar que el paquete `backend` sea importable
# --------------------------------------------------------------------

BASE_DIR = Path(__file__).resolve().parents[1]

if (BASE_DIR / "backend").exists():
    sys.path.insert(0, str(BASE_DIR))
elif (BASE_DIR / "fijini_ai" / "backend").exists():
    sys.path.insert(0, str(BASE_DIR / "fijini_ai"))


def _nuevo_email(sufijo: str) -> str:
    return f"test_{sufijo}_{uuid.uuid4().hex}@example.com"


@pytest.fixture()
def auth_headers(client) -> dict:
    email = _nuevo_email("apuestas")
    password = "Pass12345"

    resp_reg = client.post("/usuarios/registro", json={"email": email, "password": password})
    assert resp_reg.status_code == 200, resp_reg.text

    resp_login = client.post("/usuarios/login", data={"username": email, "password": password})
    assert resp_login.status_code == 200, resp_login.text

    token = resp_login.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def crear_partido_test(db_path: Path) -> int:
    """
    Crea un partido de prueba en la tabla 'partidos' y devuelve su id.

    Usamos un match_id único con uuid4 para no chocar con la UNIQUE constraint.
    """
    conn = sqlite3.connect(db_path)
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
    client,
    auth_headers: dict,
    db_path: Path,
    tipo: str = "1X2",
    monto: float = 1000.0,
) -> int:
    """
    Crea una apuesta de prueba usando el endpoint POST /apuestas
    y devuelve el id de la apuesta creada.
    """
    partido_id = crear_partido_test(db_path)

    payload = {
        "partido_id": partido_id,
        "tipo": tipo,
        "monto": monto,
    }

    response = client.post("/apuestas", json=payload, headers=auth_headers)
    assert response.status_code == 201, response.text

    data = response.json()
    return data["id"]


# --------------------------------------------------------------------
# Tests para POST /apuestas
# --------------------------------------------------------------------

def test_crear_apuesta_ok(client, auth_headers, isolated_database):
    """
    Debe crear una apuesta cuando el partido existe.
    """
    partido_id = crear_partido_test(isolated_database)

    payload = {
        "partido_id": partido_id,
        "tipo": "1X2",
        "monto": 1000.0,
    }

    response = client.post("/apuestas", json=payload, headers=auth_headers)
    assert response.status_code == 201

    data = response.json()
    assert data["partido_id"] == partido_id
    assert "usuario_id" in data
    assert data["tipo"] == "1X2"
    assert data["monto"] == 1000.0
    assert data["estado"] == "pendiente"
    assert "id" in data
    assert isinstance(data["id"], int)


def test_crear_apuesta_partido_inexistente(client, auth_headers, isolated_database):
    """
    Debe devolver 404 si el partido no existe.
    """
    conn = sqlite3.connect(isolated_database)
    cur = conn.cursor()
    cur.execute("SELECT COALESCE(MAX(id), 0) FROM partidos;")
    max_id = cur.fetchone()[0]
    conn.close()

    partido_invalido = max_id + 1000

    payload = {
        "partido_id": partido_invalido,
        "tipo": "1X2",
        "monto": 500.0,
    }

    response = client.post("/apuestas", json=payload, headers=auth_headers)
    assert response.status_code == 404

    data = response.json()
    assert "detail" in data
    assert "No existe partido" in data["detail"]


# --------------------------------------------------------------------
# Tests para GET /apuestas/historial con filtro por estado
# --------------------------------------------------------------------

def test_historial_filtrado_por_estado_ganada(client, auth_headers, isolated_database):
    """
    Debe devolver en el historial la apuesta marcada como 'ganada'
    cuando filtramos por estado=ganada.
    """
    apuesta_id = crear_apuesta_test(client, auth_headers, isolated_database, monto=600.0)

    resp_patch = client.patch(
        f"/apuestas/{apuesta_id}",
        json={"estado": "ganada"},
        headers=auth_headers,
    )
    assert resp_patch.status_code == 200

    params = {
        "page": 1,
        "page_size": 50,
        "estado": "ganada",
    }
    response = client.get("/apuestas/historial", params=params, headers=auth_headers)
    assert response.status_code == 200

    data = response.json()
    assert "apuestas" in data
    assert data["page"] == 1

    assert any(
        a["id"] == apuesta_id and a["estado"] == "ganada"
        for a in data["apuestas"]
    )


# --------------------------------------------------------------------
# Tests para GET /apuestas/recomendar
# --------------------------------------------------------------------

def test_recomendar_apuestas_ok(client, auth_headers):
    """
    Debe devolver una lista de apuestas recomendadas (simuladas).
    """
    params = {
        "cantidad": 2,
        "min_probabilidad": 0.5,
    }

    response = client.get("/apuestas/recomendar", params=params, headers=auth_headers)
    assert response.status_code == 200

    data = response.json()
    assert isinstance(data, list)
    assert len(data) <= 2

    for item in data:
        assert "id" in item
        assert "partido" in item
        assert "mercado" in item
        assert "pick" in item
        assert "probabilidad" in item
        assert "cuota" in item
        assert "liga" in item
        assert "origen" in item


# --------------------------------------------------------------------
# Tests para GET /apuestas/{id}
# --------------------------------------------------------------------

def test_obtener_apuesta_por_id_ok(client, auth_headers, isolated_database):
    """
    Debe devolver 200 y la apuesta correcta cuando el id existe.
    """
    apuesta_id = crear_apuesta_test(client, auth_headers, isolated_database, monto=750.0)

    response = client.get(f"/apuestas/{apuesta_id}", headers=auth_headers)
    assert response.status_code == 200

    data = response.json()
    assert data["id"] == apuesta_id
    assert data["monto"] == 750.0
    assert data["estado"] == "pendiente"
    assert "partido_id" in data
    assert "usuario_id" in data


def test_obtener_apuesta_por_id_not_found(client, auth_headers):
    """
    Debe devolver 404 cuando la apuesta no existe.
    """
    response = client.get("/apuestas/9999999", headers=auth_headers)
    assert response.status_code == 404

    data = response.json()
    assert "detail" in data
    assert "Apuesta no encontrada" in data["detail"]


# --------------------------------------------------------------------
# Tests para PATCH /apuestas/{id} (actualizar estado)
# --------------------------------------------------------------------

def test_actualizar_estado_apuesta_ok(client, auth_headers, isolated_database):
    """
    Debe actualizar el estado de la apuesta a 'ganada'.
    """
    apuesta_id = crear_apuesta_test(client, auth_headers, isolated_database, monto=500.0)

    patch_response = client.patch(
        f"/apuestas/{apuesta_id}",
        json={"estado": "ganada"},
        headers=auth_headers,
    )
    assert patch_response.status_code == 200

    data = patch_response.json()
    assert data["id"] == apuesta_id
    assert data["estado"] == "ganada"

    get_response = client.get(f"/apuestas/{apuesta_id}", headers=auth_headers)
    assert get_response.status_code == 200
    data_get = get_response.json()
    assert data_get["estado"] == "ganada"


def test_historial_requiere_auth(client):
    """
    Sin token, /apuestas/historial debe responder 401.
    """
    resp = client.get("/apuestas/historial")
    assert resp.status_code == 401
