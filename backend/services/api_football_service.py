"""Integración con API-Football con validación perezosa de credenciales."""
from __future__ import annotations

import logging
import os
from typing import Any, Dict, List, Optional

import requests

API_KEY = os.getenv("API_FOOTBALL_KEY")
API_MODE = os.getenv("API_MODE", "simulado").lower()
BASE = os.getenv("API_FOOTBALL_BASE", "https://v3.football.api-sports.io")

log = logging.getLogger(__name__)


def _build_headers() -> Dict[str, str]:
    if API_MODE == "simulado":
        return {}

    if not API_KEY or API_KEY.strip() in {"", "tu_api_key"}:
        raise RuntimeError(
            "❌ API_FOOTBALL_KEY no configurada o inválida en .env"
        )

    return {
        "x-apisports-key": API_KEY,
        "x-rapidapi-host": "v3.football.api-sports.io",
    }


def _get(endpoint: str, params: Dict[str, Any]) -> Dict[str, Any]:
    """Petición genérica a API-Football."""
    if API_MODE == "simulado":
        log.debug(
            "API-Football en modo simulado: se retorna respuesta vacía para %s",
            endpoint,
        )
        return {"response": []}

    headers = _build_headers()
    url = f"{BASE.rstrip('/')}/{endpoint}"
    response = requests.get(url, headers=headers, params=params, timeout=20)

    if response.status_code == 403:
        log.error(
            "❌ Acceso denegado (403). Verificá tu API Key o plan. URL: %s",
            response.url,
        )
    elif response.status_code == 401:
        log.error(
            "❌ API Key inválida (401 Unauthorized). Revisá tu clave en el dashboard."
        )
    elif response.status_code >= 400:
        log.error("⚠️ Error HTTP %s: %s", response.status_code, response.text)

    response.raise_for_status()
    return response.json()


def obtener_partidos_por_fecha(
    fecha_iso: str, liga: Optional[int] = None
) -> List[Dict[str, Any]]:
    """Devuelve todos los partidos (fixtures) jugados en una fecha específica."""
    params: Dict[str, Any] = {"date": fecha_iso, "timezone": "UTC"}
    if liga is not None:
        params["league"] = liga
    data = _get("fixtures", params)
    return data.get("response", [])


def obtener_estadisticas_partido(fixture_id: int) -> Dict[str, Any]:
    """Devuelve las estadísticas del partido por fixture_id."""
    data = _get("fixtures/statistics", {"fixture": fixture_id})
    return data.get("response", [])


def obtener_lineas_tiempo_partido(fixture_id: int) -> Dict[str, Any]:
    """Devuelve los eventos (goles, tarjetas, etc.) de un partido."""
    data = _get("fixtures/events", {"fixture": fixture_id})
    return data.get("response", [])
