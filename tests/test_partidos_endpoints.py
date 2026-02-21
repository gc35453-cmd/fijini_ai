from pathlib import Path
import sys
import uuid

import pytest
from fastapi.testclient import TestClient

# Aseguramos que la raíz del proyecto (C:\Fijini_ai_web) esté en sys.path
BASE_DIR = Path(__file__).resolve().parents[1]
sys.path.append(str(BASE_DIR))

from backend.main import app  # noqa: E402

client = TestClient(app)

# --------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------

def _nuevo_email(sufijo: str) -> str:
    return f"test_{sufijo}_{uuid.uuid4().hex}@example.com"


def _auth_headers() -> dict:
    email = _nuevo_email("partidos")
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


# --------------------------------------------------------------------
# Tests para POST /partidos/analizar
# --------------------------------------------------------------------

def test_analizar_partido_requiere_auth():
    resp = client.post("/partidos/analizar", json=_payload_base())
    assert resp.status_code == 401, resp.text


def test_analizar_partido_ok_con_stats_en_request(monkeypatch):
    """
    Debe analizar un partido usando stats enviados en el request y
    devolver 200 con la estructura correcta.
    """

    # Fake del modelo IA para no depender del XGBoost real
    def fake_analizar_partido_real(features, contexto=None):
        return {
            "prediccion": {
                "win_prob_local": 0.6,
                "draw_prob": 0.2,
                "win_prob_visitante": 0.2,
            },
            "confianza": 0.85,
            "kelly": {"1": 0.1, "X": 0.05, "2": 0.02},
            # Podemos omitir timestamp: el endpoint usará datetime.now(timezone.utc)
        }

    # Parcheamos la función que usa el router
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

    response = client.post("/partidos/analizar", json=payload, headers=auth_headers())
    assert response.status_code == 200, response.text

    data = response.json()

    # Equipos correctos
    assert data["equipo_local"] == payload["equipo_local"]
    assert data["equipo_visitante"] == payload["equipo_visitante"]

    # Predicción viene del fake
    assert data["prediccion"]["win_prob_local"] == pytest.approx(0.6)
    assert data["prediccion"]["draw_prob"] == pytest.approx(0.2)
    assert data["prediccion"]["win_prob_visitante"] == pytest.approx(0.2)

    # Confianza y kelly del fake
    # Confianza del fake
    assert data["confianza"] == pytest.approx(0.85)

    # kelly está presente y tiene la estructura del schema KellyInfo
    assert "kelly" in data
    assert set(data["kelly"].keys()) == {"apuesta_sugerida", "amount", "ev", "recomendacion"}

    # Stats local deben respetar lo que enviamos (convertidos a float)
    stats_local = data["stats_local"]
    assert stats_local["goles_promedio"] == pytest.approx(2.0)
    assert stats_local["goles_contra_promedio"] == pytest.approx(0.5)
    assert stats_local["posesion"] == pytest.approx(60.0)
    assert stats_local["win_rate"] == pytest.approx(0.7)
    assert stats_local["tiros_promedio"] == pytest.approx(10.0)
    assert stats_local["form_factor"] == pytest.approx(0.9)

    # Stats visitante también deberían estar presentes
    stats_visitante = data["stats_visitante"]
    assert stats_visitante["goles_promedio"] == pytest.approx(1.2)
    assert stats_visitante["goles_contra_promedio"] == pytest.approx(1.1)
    assert stats_visitante["posesion"] == pytest.approx(40.0)
    assert stats_visitante["win_rate"] == pytest.approx(0.4)
    assert stats_visitante["tiros_promedio"] == pytest.approx(7.0)
    assert stats_visitante["form_factor"] == pytest.approx(0.3)

    # Debe venir un timestamp (string ISO)
    assert "timestamp" in data
    assert isinstance(data["timestamp"], str)


def test_analizar_partido_ok_con_stats_por_defecto(monkeypatch):
    """
    Si no se envían stats_local ni stats_visitante y no hay partido en BD,
    debe usar los valores por defecto de _stats_default().
    """

    def fake_analizar_partido_real(features, contexto=None):
        # No nos importa la predicción exacta aquí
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

    response = client.post("/partidos/analizar", json=payload, headers=auth_headers())
    assert response.status_code == 200, response.text

    data = response.json()
    stats_local = data["stats_local"]
    stats_visitante = data["stats_visitante"]

    # Valores por defecto de _stats_default():
    # {
    #   "goles_promedio": 1.0,
    #   "goles_contra_promedio": 1.0,
    #   "posesion": 50.0,
    #   "win_rate": 0.5,
    #   "tiros_promedio": 8.0,
    #   "form_factor": 0.5,
    #   "amarillas": 0.0,
    # }
    for stats in (stats_local, stats_visitante):
        assert stats["goles_promedio"] == pytest.approx(1.0)
        assert stats["goles_contra_promedio"] == pytest.approx(1.0)
        assert stats["posesion"] == pytest.approx(50.0)
        assert stats["win_rate"] == pytest.approx(0.5)
        assert stats["tiros_promedio"] == pytest.approx(8.0)
        assert stats["form_factor"] == pytest.approx(0.5)


def test_analizar_partido_modelo_no_encontrado(monkeypatch):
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

    response = client.post("/partidos/analizar", json=payload, headers=auth_headers())
    assert response.status_code == 500

    data = response.json()
    assert "detail" in data
    assert "El modelo IA no se encontró" in data["detail"]
