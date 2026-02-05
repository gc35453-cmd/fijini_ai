import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from typing import Any, Dict
import pytest

from backend.services import api_football_service
from unittest.mock import MagicMock
from fastapi import HTTPException

def test_get_sin_api_key_usa_modo_simulado(monkeypatch):
    """
    Si API_KEY es None, _get debe devolver {"response": []} sin llamar a la red.
    """
    # Forzamos modo simulado
    monkeypatch.setattr(api_football_service, "API_KEY", None, raising=False)
    monkeypatch.setenv("API_FOOTBALL_SIMULATE", "true")

    data = api_football_service._get("fixtures", {"date": "2025-01-01"})
    assert data == {"response": []}

def test_get_sin_api_key_sin_simulacion_falla(monkeypatch):
    monkeypatch.setattr(api_football_service, "API_KEY", None, raising=False)
    monkeypatch.delenv("API_FOOTBALL_SIMULATE", raising=False)

    with pytest.raises(HTTPException) as exc:
        api_football_service._get("fixtures", {"date": "2025-01-01"})

    assert exc.value.status_code == 503


def test_obtener_partidos_por_fecha_con_liga_usa_get_y_devuelve_response(monkeypatch):
    """
    obtener_partidos_por_fecha debe:
    - Llamar a _get -> requests.get
    - Devolver la lista en 'response'
    """
    # Forzamos que no se vaya por el early-return de API_KEY
    monkeypatch.setattr(api_football_service, "API_KEY", "fake-key", raising=False)
    monkeypatch.setattr(
        api_football_service,
        "HEADERS",
        {"x-apisports-key": "fake-key"},
        raising=False,
    )

    called: Dict[str, Any] = {}

    def fake_get(url, headers=None, params=None, timeout=None):
        called["url"] = url
        called["headers"] = headers
        called["params"] = params

        class DummyResp:
            status_code = 200
            text = "OK"

            def raise_for_status(self):
                pass

            def json(self):
                return {"response": [{"fixture": 123}, {"fixture": 456}]}

        return DummyResp()

    monkeypatch.setattr(api_football_service.requests, "get", fake_get)

    fixtures = api_football_service.obtener_partidos_por_fecha(
        "2025-01-01",
        liga=39,
    )

    assert isinstance(fixtures, list)
    assert fixtures and fixtures[0]["fixture"] == 123
    # Verificamos que compuso bien la URL y los params
    assert "fixtures" in called["url"]
    assert called["params"]["date"] == "2025-01-01"
    assert called["params"]["league"] == 39


def test_obtener_estadisticas_partido_devuelve_lista(monkeypatch):
    """
    obtener_estadisticas_partido debe devolver la lista en response.
    """
    monkeypatch.setattr(api_football_service, "API_KEY", "fake-key", raising=False)

    def fake_get(url, headers=None, params=None, timeout=None):
        class DummyResp:
            status_code = 200
            text = "OK"

            def raise_for_status(self):
                pass

            def json(self):
                return {"response": [{"team": {"id": 1}, "statistics": []}]}

        return DummyResp()

    monkeypatch.setattr(api_football_service.requests, "get", fake_get)

    stats = api_football_service.obtener_estadisticas_partido(999)
    assert isinstance(stats, list)
    assert stats[0]["team"]["id"] == 1


def test_obtener_lineas_tiempo_partido_devuelve_lista(monkeypatch):
    """
    obtener_lineas_tiempo_partido debe devolver la lista en response.
    """
    monkeypatch.setattr(api_football_service, "API_KEY", "fake-key", raising=False)

    def fake_get(url, headers=None, params=None, timeout=None):
        class DummyResp:
            status_code = 200
            text = "OK"

            def raise_for_status(self):
                pass

            def json(self):
                return {
                    "response": [
                        {"time": {"elapsed": 10}, "type": "Goal"},
                        {"time": {"elapsed": 45}, "type": "Card"},
                    ]
                }

        return DummyResp()

    monkeypatch.setattr(api_football_service.requests, "get", fake_get)

    eventos = api_football_service.obtener_lineas_tiempo_partido(999)
    assert isinstance(eventos, list)
    assert eventos[0]["type"] == "Goal"

def test_obtener_competiciones_simulado(monkeypatch):
    monkeypatch.setattr(api_football_service, "API_KEY", None, raising=False)
    monkeypatch.setenv("API_FOOTBALL_SIMULATE", "true")
    out = api_football_service.obtener_competiciones()
    assert out == []


def test_obtener_fixtures_por_liga_y_fecha_simulado(monkeypatch):
    monkeypatch.setattr(api_football_service, "API_KEY", None, raising=False)
    monkeypatch.setenv("API_FOOTBALL_SIMULATE", "true")
    out = api_football_service.obtener_fixtures_por_liga_y_fecha("128", "2026-01-01")
    assert out == []


def test_obtener_team_statistics_simulado(monkeypatch):
    monkeypatch.setattr(api_football_service, "API_KEY", None, raising=False)
    monkeypatch.setenv("API_FOOTBALL_SIMULATE", "true")
    out = api_football_service.obtener_team_statistics("1", "128", "2025")
    assert out == {}

def test_obtener_competiciones_llama_get(monkeypatch):
    monkeypatch.setattr(api_football_service, "API_KEY", "fake-key", raising=False)

    def fake__get(endpoint, params, cache_key=None, ttl=3600):
        assert endpoint == "leagues"
        assert params == {}
        return {"response": [{"league": {"id": 128}}]}

    monkeypatch.setattr(api_football_service, "_get", fake__get, raising=False)

    out = api_football_service.obtener_competiciones()
    assert out == [{"league": {"id": 128}}]


def test_obtener_fixtures_por_liga_y_fecha_llama_get(monkeypatch):
    monkeypatch.setattr(api_football_service, "API_KEY", "fake-key", raising=False)

    def fake__get(endpoint, params, cache_key=None, ttl=3600):
        assert endpoint == "fixtures"
        assert params["league"] == "128"
        assert params["date"] == "2026-01-01"
        return {"response": [{"fixture": {"id": 1}}]}

    monkeypatch.setattr(api_football_service, "_get", fake__get, raising=False)

    out = api_football_service.obtener_fixtures_por_liga_y_fecha("128", "2026-01-01")
    assert out == [{"fixture": {"id": 1}}]


def test_obtener_team_statistics_llama_get(monkeypatch):
    monkeypatch.setattr(api_football_service, "API_KEY", "fake-key", raising=False)

    def fake__get(endpoint, params, cache_key=None, ttl=3600):
        assert endpoint == "teams/statistics"
        assert params["league"] == "128"
        assert params["season"] == "2025"
        assert params["team"] == "1"
        return {"response": {"goals": {"for": {"average": {"total": "1.2"}}}}}

    monkeypatch.setattr(api_football_service, "_get", fake__get, raising=False)

    out = api_football_service.obtener_team_statistics("1", "128", "2025")
    assert out["goals"]["for"]["average"]["total"] == "1.2"
