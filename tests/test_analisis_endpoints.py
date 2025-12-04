from pathlib import Path
import sys
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

# ------------------------------------------------------------------
# Configurar sys.path para poder importar backend.*
# ------------------------------------------------------------------

BASE_DIR = Path(__file__).resolve().parents[1]
sys.path.append(str(BASE_DIR))

from backend.main import app  # noqa: E402
from backend.database import SessionLocal  # noqa: E402
from backend import models  # noqa: E402

client = TestClient(app)


# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------


def crear_analisis_en_db(
    equipo_local: str = "Analisis Test Local",
    equipo_visitante: str = "Analisis Test Visitante",
    fecha_analisis: datetime | None = None,
    recomendacion: str | None = "LOCAL",
) -> models.AnalisisIA:
    """
    Crea un registro de AnalisisIA en la base de datos real de Fijini.ai
    y lo devuelve.
    """
    if fecha_analisis is None:
        fecha_analisis = datetime.utcnow()

    db = SessionLocal()
    try:
        analisis = models.AnalisisIA(
            equipo_local=equipo_local,
            equipo_visitante=equipo_visitante,
            fecha_analisis=fecha_analisis,
            probabilidad_local=0.55,
            probabilidad_empate=0.25,
            probabilidad_visitante=0.20,
            confianza=0.8,
            kelly_stake=0.1,
            recomendacion=recomendacion,
            partido_id=None,
        )
        db.add(analisis)
        db.commit()
        db.refresh(analisis)
        return analisis
    finally:
        db.close()


# ------------------------------------------------------------------
# Tests: GET /analisis/exportar
# ------------------------------------------------------------------


def test_exportar_analisis_json_ok():
    """
    Debe exportar en JSON al menos un análisis filtrando por equipo.
    """
    analisis = crear_analisis_en_db(
        equipo_local="Analisis Export JSON Local",
        equipo_visitante="Analisis Export JSON Visitante",
    )

    params = {
        "formato": "json",
        "equipo": "Analisis Export JSON Local",
    }

    response = client.get("/analisis/exportar", params=params)
    assert response.status_code == 200, response.text

    data = response.json()
    assert "total" in data
    assert "analisis" in data
    assert data["total"] >= 1
    assert len(data["analisis"]) >= 1

    # Verificamos que al menos uno de los análisis corresponda al equipo
    assert any(
        item["local"] == analisis.equipo_local
        or item["visitante"] == analisis.equipo_local
        for item in data["analisis"]
    )


def test_exportar_analisis_csv_ok():
    """
    Debe exportar en CSV con encabezados correctos.
    """
    crear_analisis_en_db(
        equipo_local="Analisis Export CSV Local",
        equipo_visitante="Analisis Export CSV Visitante",
    )

    params = {
        "formato": "csv",
        "equipo": "Analisis Export CSV Local",
    }

    response = client.get("/analisis/exportar", params=params)
    assert response.status_code == 200, response.text
    # Debe ser CSV
    assert "text/csv" in response.headers.get("content-type", "")

    content = response.text
    lines = content.splitlines()
    assert len(lines) >= 2  # encabezado + al menos una fila

    header = lines[0]
    assert "ID,Fecha,Local,Visitante" in header


def test_exportar_analisis_fecha_desde_invalida():
    """
    Si se pasa fecha_desde con formato inválido, debe devolver 400.
    """
    params = {
        "formato": "json",
        "fecha_desde": "2025-13-01",  # mes inválido
    }

    response = client.get("/analisis/exportar", params=params)
    assert response.status_code == 400
    data = response.json()
    assert "fecha_desde" in data["detail"]


# ------------------------------------------------------------------
# Tests: GET /analisis/historial
# ------------------------------------------------------------------


def test_historial_analisis_ok_con_filtro_equipo():
    """
    Debe devolver historial paginado filtrando por equipo.
    """
    equipo_local = "Analisis Historial Local"
    crear_analisis_en_db(
        equipo_local=equipo_local,
        equipo_visitante="Analisis Historial Visitante",
    )

    params = {
        "equipo": equipo_local,
        "page": 1,
        "page_size": 10,
    }

    response = client.get("/analisis/historial", params=params)
    assert response.status_code == 200, response.text

    data = response.json()
    assert "total" in data
    assert "analisis" in data
    assert data["total"] >= 1
    assert len(data["analisis"]) >= 1

    # Comprobamos que la respuesta tiene la forma esperada
    item = data["analisis"][0]
    assert "id" in item
    assert "fecha" in item
    assert "local" in item
    assert "visitante" in item
    assert "probabilidades" in item
    assert "confianza" in item
    assert "kelly_stake" in item


def test_historial_analisis_fecha_invalida():
    """
    Si se pasa fecha_desde inválida, debe devolver 400.
    """
    params = {
        "fecha_desde": "2025-99-99",
        "page": 1,
        "page_size": 10,
    }

    response = client.get("/analisis/historial", params=params)
    assert response.status_code == 400
    data = response.json()
    assert "fecha_desde" in data["detail"]


# ------------------------------------------------------------------
# Tests: GET /analisis/{id} y DELETE /analisis/{id}
# ------------------------------------------------------------------


def test_obtener_y_eliminar_analisis_por_id():
    """
    Debe obtener el detalle de un análisis y luego poder eliminarlo.
    """
    analisis = crear_analisis_en_db(
        equipo_local="Analisis Detalle Local",
        equipo_visitante="Analisis Detalle Visitante",
    )

    # 1) Obtener detalle
    response = client.get(f"/analisis/{analisis.id}")
    assert response.status_code == 200, response.text

    data = response.json()
    assert data["id"] == analisis.id
    assert data["equipo_local"] == "Analisis Detalle Local"
    assert data["equipo_visitante"] == "Analisis Detalle Visitante"
    assert "probabilidad_local" in data
    assert "probabilidad_empate" in data
    assert "probabilidad_visitante" in data

    # 2) Eliminar
    response_del = client.delete(f"/analisis/{analisis.id}")
    assert response_del.status_code == 204

    # 3) Verificar que ya no existe
    response_get_again = client.get(f"/analisis/{analisis.id}")
    assert response_get_again.status_code == 404


def test_obtener_analisis_inexistente():
    """
    Debe devolver 404 si se consulta un análisis que no existe.
    """
    response = client.get("/analisis/999999999")
    assert response.status_code == 404


# ------------------------------------------------------------------
# Tests: DELETE /analisis/bulk
# ------------------------------------------------------------------

def test_eliminar_analisis_masivo():
    """
    Debe eliminar múltiples análisis pasando la lista de IDs.
    """
    a1 = crear_analisis_en_db(
        equipo_local="Analisis Bulk Local 1",
        equipo_visitante="Analisis Bulk Visitante 1",
    )
    a2 = crear_analisis_en_db(
        equipo_local="Analisis Bulk Local 2",
        equipo_visitante="Analisis Bulk Visitante 2",
    )

    ids = [a1.id, a2.id]

    # En este endpoint, FastAPI espera la lista de IDs en el body (JSON)
    response = client.request("DELETE", "/analisis/bulk", json=ids)
    assert response.status_code == 200, response.text

    data = response.json()
    assert data["ids_solicitados"] == 2
    assert data["eliminados"] >= 1

    # Confirmar que ya no existen
    resp_a1 = client.get(f"/analisis/{a1.id}")
    resp_a2 = client.get(f"/analisis/{a2.id}")
    assert resp_a1.status_code == 404
    assert resp_a2.status_code == 404

# ------------------------------------------------------------------
# Tests: GET /analisis/stats/resumen
# ------------------------------------------------------------------


def test_stats_resumen_estructura_ok():
    """
    Verifica que /analisis/stats/resumen siempre devuelve una estructura válida,
    tanto si hay análisis como si no.
    """
    response = client.get("/analisis/stats/resumen")
    assert response.status_code == 200, response.text

    data = response.json()
    # Claves principales
    assert "total_analisis" in data
    assert "confianza_promedio" in data
    assert "kelly_promedio" in data
    assert "recomendaciones" in data
    assert "top_equipos" in data

    assert isinstance(data["total_analisis"], int)
    assert isinstance(data["recomendaciones"], dict)
    assert isinstance(data["top_equipos"], list)
