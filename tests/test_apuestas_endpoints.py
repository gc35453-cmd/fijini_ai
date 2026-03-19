from pathlib import Path
import sqlite3
import sys
import uuid
from datetime import datetime, timedelta, timezone

import pytest

# --------------------------------------------------------------------
# Asegurar que el paquete `backend` sea importable
# --------------------------------------------------------------------

BASE_DIR = Path(__file__).resolve().parents[1]

if (BASE_DIR / "backend").exists():
    sys.path.insert(0, str(BASE_DIR))
elif (BASE_DIR / "avenor_ai" / "backend").exists():
    sys.path.insert(0, str(BASE_DIR / "avenor_ai"))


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


def crear_partido_y_analisis_hoy(db_path: Path) -> int:
    conn = sqlite3.connect(db_path)
    try:
        cur = conn.cursor()
        match_id = f"TEST-MATCH-RECS-HOY-{uuid.uuid4()}"
        now_utc = datetime.now(timezone.utc)
        kickoff_utc = now_utc.replace(minute=0, second=0, microsecond=0) + timedelta(hours=2)
        analisis_utc = now_utc.replace(microsecond=0)
        cur.execute(
            """
            INSERT INTO partidos (match_id, equipo_local, equipo_visitante, fecha, liga, stats_local, stats_visitante)
            VALUES (?, ?, ?, ?, ?, ?, ?);
            """,
            (
                match_id,
                "Equipo Local Hoy",
                "Equipo Visitante Hoy",
                kickoff_utc.isoformat(),
                "Liga Test",
                "{}",
                "{}",
            ),
        )
        partido_id = int(cur.lastrowid)
        cur.execute(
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
                partido_id,
                "Equipo Local Hoy",
                "Equipo Visitante Hoy",
                0.70,
                0.20,
                0.10,
                0.90,
                0.01,
                "local",
                "{}",
                "{}",
                "{}",
                analisis_utc.isoformat(),
            ),
        )
        conn.commit()
        return partido_id
    finally:
        conn.close()


def crear_partido_y_analisis_hoy_iniciado(db_path: Path) -> int:
    conn = sqlite3.connect(db_path)
    try:
        cur = conn.cursor()
        match_id = f"TEST-MATCH-RECS-HOY-INICIADO-{uuid.uuid4()}"
        kickoff_utc = (datetime.now(timezone.utc) - timedelta(hours=2)).replace(microsecond=0)
        analisis_utc = datetime.now(timezone.utc).replace(microsecond=0)
        cur.execute(
            """
            INSERT INTO partidos (match_id, equipo_local, equipo_visitante, fecha, liga, stats_local, stats_visitante)
            VALUES (?, ?, ?, ?, ?, ?, ?);
            """,
            (
                match_id,
                "Equipo Local Hoy Iniciado",
                "Equipo Visitante Hoy Iniciado",
                kickoff_utc.isoformat(),
                "Liga Test",
                "{}",
                "{}",
            ),
        )
        partido_id = int(cur.lastrowid)
        cur.execute(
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
                partido_id,
                "Equipo Local Hoy Iniciado",
                "Equipo Visitante Hoy Iniciado",
                0.70,
                0.20,
                0.10,
                0.90,
                0.01,
                "local",
                "{}",
                "{}",
                "{}",
                analisis_utc.isoformat(),
            ),
        )
        conn.commit()
        return partido_id
    finally:
        conn.close()


def crear_partido_y_analisis_hoy_stale(db_path: Path) -> int:
    conn = sqlite3.connect(db_path)
    try:
        cur = conn.cursor()
        match_id = f"TEST-MATCH-RECS-HOY-STALE-{uuid.uuid4()}"
        now_utc = datetime.now(timezone.utc)
        kickoff_utc = now_utc.replace(minute=0, second=0, microsecond=0) + timedelta(hours=2)
        analisis_utc = (now_utc - timedelta(hours=10)).replace(microsecond=0)
        cur.execute(
            """
            INSERT INTO partidos (match_id, equipo_local, equipo_visitante, fecha, liga, stats_local, stats_visitante)
            VALUES (?, ?, ?, ?, ?, ?, ?);
            """,
            (
                match_id,
                "Equipo Local Hoy Stale",
                "Equipo Visitante Hoy Stale",
                kickoff_utc.isoformat(),
                "Liga Test",
                "{}",
                "{}",
            ),
        )
        partido_id = int(cur.lastrowid)
        cur.execute(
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
                partido_id,
                "Equipo Local Hoy Stale",
                "Equipo Visitante Hoy Stale",
                0.70,
                0.20,
                0.10,
                0.90,
                0.01,
                "local",
                "{}",
                "{}",
                "{}",
                analisis_utc.isoformat(),
            ),
        )
        conn.commit()
        return partido_id
    finally:
        conn.close()


def crear_partido_y_analisis_ayer(db_path: Path) -> int:
    conn = sqlite3.connect(db_path)
    try:
        cur = conn.cursor()
        match_id = f"TEST-MATCH-RECS-AYER-{uuid.uuid4()}"
        kickoff_utc = (datetime.now(timezone.utc) - timedelta(days=1)).replace(microsecond=0)
        cur.execute(
            """
            INSERT INTO partidos (match_id, equipo_local, equipo_visitante, fecha, liga, stats_local, stats_visitante)
            VALUES (?, ?, ?, ?, ?, ?, ?);
            """,
            (
                match_id,
                "Equipo Local Ayer",
                "Equipo Visitante Ayer",
                kickoff_utc.isoformat(),
                "Liga Test",
                "{}",
                "{}",
            ),
        )
        partido_id = int(cur.lastrowid)
        cur.execute(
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
                partido_id,
                "Equipo Local Ayer",
                "Equipo Visitante Ayer",
                0.72,
                0.18,
                0.10,
                0.91,
                0.01,
                "local",
                "{}",
                "{}",
                "{}",
                kickoff_utc.isoformat(),
            ),
        )
        conn.commit()
        return partido_id
    finally:
        conn.close()


def crear_dos_partidos_mismo_nombre_hoy(db_path: Path) -> tuple[int, int]:
    conn = sqlite3.connect(db_path)
    try:
        cur = conn.cursor()
        now_utc = datetime.now(timezone.utc)
        kickoff_base = now_utc.replace(minute=0, second=0, microsecond=0) + timedelta(hours=2)
        analisis_ts = now_utc.replace(microsecond=0)
        equipo_local = "Equipo Colision Local"
        equipo_visitante = "Equipo Colision Visitante"

        partido_ids: list[int] = []
        probabilidades_local = [0.70, 0.65]

        for idx, p_local in enumerate(probabilidades_local, start=1):
            match_id = f"TEST-MATCH-COLLISION-{idx}-{uuid.uuid4()}"
            kickoff_utc = kickoff_base + timedelta(minutes=idx)
            cur.execute(
                """
                INSERT INTO partidos (match_id, equipo_local, equipo_visitante, fecha, liga, stats_local, stats_visitante)
                VALUES (?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    match_id,
                    equipo_local,
                    equipo_visitante,
                    kickoff_utc.isoformat(),
                    "Liga Test",
                    "{}",
                    "{}",
                ),
            )
            partido_id = int(cur.lastrowid)
            partido_ids.append(partido_id)
            cur.execute(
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
                    partido_id,
                    equipo_local,
                    equipo_visitante,
                    p_local,
                    0.20,
                    max(0.0, 1.0 - p_local - 0.20),
                    0.90,
                    0.01,
                    "local",
                    "{}",
                    "{}",
                    "{}",
                    analisis_ts.isoformat(),
                ),
            )

        conn.commit()
        return partido_ids[0], partido_ids[1]
    finally:
        conn.close()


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

def test_recomendar_apuestas_ok(client, auth_headers, isolated_database):
    """
    Debe devolver una lista de apuestas recomendadas reales del día operativo.
    """
    crear_partido_y_analisis_hoy(isolated_database)
    params = {
        "cantidad": 2,
        "min_probabilidad": 0.5,
    }

    response = client.get("/apuestas/recomendar", params=params, headers=auth_headers)
    assert response.status_code == 200

    data = response.json()
    assert isinstance(data, list)
    assert 1 <= len(data) <= 2

    for item in data:
        assert "id" in item
        assert "partido" in item
        assert "mercado" in item
        assert "pick" in item
        assert "probabilidad" in item
        assert "cuota" in item
        assert "liga" in item
        assert "origen" in item
        assert item["origen"] == "analisis_ml"
        assert item.get("partido_id") is not None


def test_recomendar_apuestas_no_colapsa_partidos_distintos_con_mismo_nombre(
    client,
    auth_headers,
    isolated_database,
):
    partido_id_1, partido_id_2 = crear_dos_partidos_mismo_nombre_hoy(isolated_database)
    response = client.get(
        "/apuestas/recomendar",
        params={"cantidad": 10, "min_probabilidad": 0.5},
        headers=auth_headers,
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert isinstance(data, list)

    ids = {int(item.get("partido_id")) for item in data if item.get("partido_id") is not None}
    assert partido_id_1 in ids, data
    assert partido_id_2 in ids, data


def test_recomendar_apuestas_rechaza_estricto_hoy_false(client, auth_headers):
    response = client.get(
        "/apuestas/recomendar",
        params={"estricto_hoy": "false"},
        headers=auth_headers,
    )
    assert response.status_code == 422, response.text
    assert "estricto_hoy=false" in str(response.json().get("detail", ""))


def test_recomendar_apuestas_rechaza_fecha_operativa_distinta_hoy(client, auth_headers):
    fecha_ayer = (datetime.now(timezone.utc) - timedelta(days=1)).date().isoformat()
    response = client.get(
        "/apuestas/recomendar",
        params={"fecha_operativa": fecha_ayer},
        headers=auth_headers,
    )
    assert response.status_code == 422, response.text
    detail = str(response.json().get("detail", ""))
    assert "fecha_operativa" in detail
    assert "fecha UTC actual" in detail


def test_recomendar_apuestas_ignora_allow_simulated_env(client, auth_headers, monkeypatch):
    monkeypatch.setenv("ALLOW_SIMULATED_RECOMMENDATIONS", "true")
    response = client.get(
        "/apuestas/recomendar",
        params={"cantidad": 2, "min_probabilidad": 0.5},
        headers=auth_headers,
    )
    assert response.status_code == 200, response.text
    assert response.json() == []


def test_recomendar_apuestas_categorizadas_fuera_de_hoy_devuelve_vacio(
    client,
    auth_headers,
    isolated_database,
):
    crear_partido_y_analisis_ayer(isolated_database)

    response = client.get(
        "/apuestas/recomendar/categorizadas",
        params={"cantidad": 10, "min_probabilidad": 0.4},
        headers=auth_headers,
    )
    assert response.status_code == 200, response.text
    assert response.json() == {"pro": [], "valor": [], "sonadoras": []}


def test_recomendar_apuestas_hoy_partido_iniciado_devuelve_vacio(client, auth_headers, isolated_database):
    crear_partido_y_analisis_hoy_iniciado(isolated_database)
    response = client.get(
        "/apuestas/recomendar",
        params={"cantidad": 2, "min_probabilidad": 0.5},
        headers=auth_headers,
    )
    assert response.status_code == 200, response.text
    assert response.json() == []


def test_recomendar_apuestas_hoy_analisis_stale_devuelve_vacio(client, auth_headers, isolated_database):
    crear_partido_y_analisis_hoy_stale(isolated_database)
    response = client.get(
        "/apuestas/recomendar",
        params={"cantidad": 2, "min_probabilidad": 0.5},
        headers=auth_headers,
    )
    assert response.status_code == 200, response.text
    assert response.json() == []


def test_recomendar_apuestas_categorizadas_rechaza_estricto_hoy_false(client, auth_headers):
    response = client.get(
        "/apuestas/recomendar/categorizadas",
        params={"estricto_hoy": "false"},
        headers=auth_headers,
    )
    assert response.status_code == 422, response.text
    assert "estricto_hoy=false" in str(response.json().get("detail", ""))


def test_recomendar_apuestas_categorizadas_rechaza_fecha_operativa_distinta_hoy(client, auth_headers):
    fecha_ayer = (datetime.now(timezone.utc) - timedelta(days=1)).date().isoformat()
    response = client.get(
        "/apuestas/recomendar/categorizadas",
        params={"fecha_operativa": fecha_ayer},
        headers=auth_headers,
    )
    assert response.status_code == 422, response.text
    detail = str(response.json().get("detail", ""))
    assert "fecha_operativa" in detail
    assert "fecha UTC actual" in detail


def test_recomendar_apuestas_categorizadas_ignora_allow_simulated_env(client, auth_headers, monkeypatch):
    monkeypatch.setenv("ALLOW_SIMULATED_RECOMMENDATIONS", "true")
    response = client.get(
        "/apuestas/recomendar/categorizadas",
        params={"cantidad": 10, "min_probabilidad": 0.4},
        headers=auth_headers,
    )
    assert response.status_code == 200, response.text
    assert response.json() == {"pro": [], "valor": [], "sonadoras": []}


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
