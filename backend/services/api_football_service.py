# backend/services/api_football_service.py
import logging
import os
from typing import Any, Dict, List, Optional

import requests

API_KEY = os.getenv("API_FOOTBALL_KEY")
BASE = os.getenv("API_FOOTBALL_BASE", "https://v3.football.api-sports.io")

HEADERS = {}
if API_KEY and API_KEY.strip() not in {"", "tu_api_key"}:
    HEADERS = {
        "x-apisports-key": API_KEY,
        "x-rapidapi-host": "v3.football.api-sports.io",
    }
else:
    API_KEY = None

log = logging.getLogger(__name__)

def _get(endpoint: str, params: Dict[str, Any]) -> Dict[str, Any]:
    """Petición genérica a API-Football."""
    if not API_KEY:
        log.warning("API_FOOTBALL_KEY no configurada. Se usará modo simulado para %s.", endpoint)
        return {"response": []}

    url = f"{BASE.rstrip('/')}/{endpoint}"
    r = requests.get(url, headers=HEADERS, params=params, timeout=20)

    # Log de errores claros
    if r.status_code == 403:
        log.error(f"❌ Acceso denegado (403). Verificá tu API Key o plan. URL: {r.url}")
    elif r.status_code == 401:
        log.error("❌ API Key inválida (401 Unauthorized). Revisá tu clave en el dashboard.")
    elif r.status_code >= 400:
        log.error(f"⚠️ Error HTTP {r.status_code}: {r.text}")

    r.raise_for_status()
    return r.json()

def obtener_partidos_por_fecha(fecha_iso: str, liga: Optional[int] = None) -> List[Dict[str, Any]]:
    """Devuelve todos los partidos (fixtures) jugados en una fecha específica."""
    params = {"date": fecha_iso, "timezone": "UTC"}
    if liga:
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
