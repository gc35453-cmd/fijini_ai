import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from typing import Any, Dict, List
import pytest

from backend.services import api_football_service
from unittest.mock import MagicMock
from fastapi import HTTPException

def test_get_sin_api_key_usa_modo_simulado(monkeypatch):
    """
    Si API_KEY es None, _get debe devolver {"response": []} sin llamar a la red.
    """
    # Forzamos modo simulado
    monkeypatch.delenv("API_FOOTBALL_KEY", raising=False)
    monkeypatch.setenv("API_FOOTBALL_SIMULATE", "true")

    data = api_football_service._get("fixtures", {"date": "2025-01-01"})
    assert data == {"response": []}

def test_get_sin_api_key_sin_simulacion_falla(monkeypatch):
    monkeypatch.delenv("API_FOOTBALL_KEY", raising=False)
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
    monkeypatch.setenv("API_FOOTBALL_KEY", "fake-key")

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
    monkeypatch.setenv("API_FOOTBALL_KEY", "fake-key")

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
    monkeypatch.setenv("API_FOOTBALL_KEY", "fake-key")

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
    monkeypatch.delenv("API_FOOTBALL_KEY", raising=False)
    monkeypatch.setenv("API_FOOTBALL_SIMULATE", "true")
    out = api_football_service.obtener_competiciones()
    assert out == []


def test_obtener_fixtures_por_liga_y_fecha_simulado(monkeypatch):
    monkeypatch.delenv("API_FOOTBALL_KEY", raising=False)
    monkeypatch.setenv("API_FOOTBALL_SIMULATE", "true")
    out = api_football_service.obtener_fixtures_por_liga_y_fecha("128", "2026-01-01")
    assert out == []


def test_obtener_team_statistics_simulado(monkeypatch):
    monkeypatch.delenv("API_FOOTBALL_KEY", raising=False)
    monkeypatch.setenv("API_FOOTBALL_SIMULATE", "true")
    out = api_football_service.obtener_team_statistics("1", "128", "2025")
    assert out == {}

def test_obtener_competiciones_llama_get(monkeypatch):
    monkeypatch.setenv("API_FOOTBALL_KEY", "fake-key")

    def fake__get(endpoint, params, cache_key=None, ttl=3600):
        assert endpoint == "leagues"
        assert params == {}
        return {"response": [{"league": {"id": 128}}]}

    monkeypatch.setattr(api_football_service, "_get", fake__get, raising=False)

    out = api_football_service.obtener_competiciones()
    assert out == [{"league": {"id": 128}}]


def test_obtener_fixtures_por_liga_y_fecha_llama_get(monkeypatch):
    monkeypatch.setenv("API_FOOTBALL_KEY", "fake-key")

    def fake__get(endpoint, params, cache_key=None, ttl=3600):
        assert endpoint == "fixtures"
        assert params["league"] == "128"
        assert params["date"] == "2026-01-01"
        return {"response": [{"fixture": {"id": 1}}]}

    monkeypatch.setattr(api_football_service, "_get", fake__get, raising=False)

    out = api_football_service.obtener_fixtures_por_liga_y_fecha("128", "2026-01-01")
    assert out == [{"fixture": {"id": 1}}]


def test_obtener_team_statistics_llama_get(monkeypatch):
    monkeypatch.setenv("API_FOOTBALL_KEY", "fake-key")

    def fake__get(endpoint, params, cache_key=None, ttl=3600):
        assert endpoint == "teams/statistics"
        assert params["league"] == "128"
        assert params["season"] == "2025"
        assert params["team"] == "1"
        return {"response": {"goals": {"for": {"average": {"total": "1.2"}}}}}

    monkeypatch.setattr(api_football_service, "_get", fake__get, raising=False)

    out = api_football_service.obtener_team_statistics("1", "128", "2025")
    assert out["goals"]["for"]["average"]["total"] == "1.2"


def test_fetch_fixtures_by_ids_meta_formatea_ids_con_guiones(monkeypatch):
    monkeypatch.setenv("API_FOOTBALL_KEY", "fake-key")
    monkeypatch.setattr(api_football_service.api_cache, "get_cached_response", lambda **kwargs: None, raising=False)
    monkeypatch.setattr(api_football_service.api_cache, "set_cached_response", lambda **kwargs: None, raising=False)

    called: Dict[str, Any] = {}

    def fake_get(url, headers=None, params=None, timeout=None):
        called["url"] = url
        called["params"] = params

        class DummyResp:
            status_code = 200
            text = "OK"
            headers = {}

            def raise_for_status(self):
                pass

            def json(self):
                return {"response": []}

        return DummyResp()

    monkeypatch.setattr(api_football_service.requests, "get", fake_get, raising=False)

    out = api_football_service.fetch_fixtures_by_ids_meta([3, 1, 2, 2])
    assert out["api_calls"] == 1
    assert "fixtures" in called["url"]
    assert called["params"]["ids"] == "1-2-3"


def test_fetch_fixtures_by_ids_meta_hace_batching_si_hay_mas_de_20_ids(monkeypatch):
    monkeypatch.setenv("API_FOOTBALL_KEY", "fake-key")
    monkeypatch.setattr(api_football_service.api_cache, "get_cached_response", lambda **kwargs: None, raising=False)
    monkeypatch.setattr(api_football_service.api_cache, "set_cached_response", lambda **kwargs: None, raising=False)

    ids_params_seen: List[str] = []

    def fake_get(url, headers=None, params=None, timeout=None):
        ids_param = str(params["ids"])
        ids_params_seen.append(ids_param)
        fixture_ids = [int(part) for part in ids_param.split("-") if part]

        class DummyResp:
            status_code = 200
            text = "OK"
            headers = {}

            def raise_for_status(self):
                pass

            def json(self):
                return {
                    "response": [
                        {"fixture": {"id": fixture_id, "status": {"short": "NS"}}}
                        for fixture_id in fixture_ids
                    ]
                }

        return DummyResp()

    monkeypatch.setattr(api_football_service.requests, "get", fake_get, raising=False)

    out = api_football_service.fetch_fixtures_by_ids_meta(list(range(1, 23)))
    assert out["api_calls"] == 2
    assert out["api_error"] is None
    assert len(out["fixtures"]) == 22
    assert len(ids_params_seen) == 2
    assert len(ids_params_seen[0].split("-")) == 20
    assert len(ids_params_seen[1].split("-")) == 2


def test_fetch_odds_by_fixture_meta_uses_bookmaker_query_key(monkeypatch):
    monkeypatch.setenv("API_FOOTBALL_KEY", "fake-key")
    called: Dict[str, Any] = {}

    def fake_get(url, headers=None, params=None, timeout=None):
        called["url"] = url
        called["params"] = dict(params or {})

        class DummyResp:
            status_code = 200
            text = "OK"
            headers = {}
            url = "https://v3.football.api-sports.io/odds"

            def raise_for_status(self):
                pass

            def json(self):
                return {"response": []}

        return DummyResp()

    monkeypatch.setattr(api_football_service.requests, "get", fake_get, raising=False)

    out = api_football_service.fetch_odds_by_fixture_meta(12001, bookmaker_id=11)

    assert out["api_error"] is None
    assert "odds" in str(called["url"])
    assert called["params"]["fixture"] == 12001
    assert called["params"]["bookmaker"] == 11
    assert "bookmaker_id" not in called["params"]


def test_request_json_usa_api_key_actual_del_entorno(monkeypatch):
    headers_seen: List[str] = []
    monkeypatch.setenv("API_FOOTBALL_KEY", "KEY1")

    def fake_get(url, headers=None, params=None, timeout=None):
        headers_seen.append(str((headers or {}).get("x-apisports-key")))

        class DummyResp:
            status_code = 200
            text = "OK"
            headers = {}
            url = "https://v3.football.api-sports.io/status"

            def raise_for_status(self):
                pass

            def json(self):
                return {"response": []}

        return DummyResp()

    monkeypatch.setattr(api_football_service.requests, "get", fake_get, raising=False)

    api_football_service._request_json("status", {})
    monkeypatch.setenv("API_FOOTBALL_KEY", "KEY2")
    api_football_service._request_json("status", {})

    assert headers_seen == ["KEY1", "KEY2"]


def test_request_json_403_incluye_hint_de_key(monkeypatch):
    monkeypatch.setenv("API_FOOTBALL_KEY", "ABCDEF1234")

    def fake_get(url, headers=None, params=None, timeout=None):
        class DummyResp:
            status_code = 403
            text = "Forbidden"
            headers = {}
            url = "https://v3.football.api-sports.io/fixtures"

            def raise_for_status(self):
                raise api_football_service.requests.exceptions.HTTPError(response=self)

            def json(self):
                return {"response": []}

        return DummyResp()

    monkeypatch.setattr(api_football_service.requests, "get", fake_get, raising=False)

    with pytest.raises(HTTPException) as exc:
        api_football_service._request_json("fixtures", {"ids": "1"})

    assert exc.value.status_code == 503
    assert "HTTP 403" in str(exc.value.detail)
    assert "key_len=10" in str(exc.value.detail)
    assert "key_last4=1234" in str(exc.value.detail)
