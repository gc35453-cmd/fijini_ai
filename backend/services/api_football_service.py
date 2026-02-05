# backend/services/api_football_service.py
import logging
import os
import time
from backend.utils import get_cached_data, set_cached_data
from typing import Any, Dict, List, Optional

import requests
from fastapi import HTTPException, status

API_KEY = os.getenv("API_FOOTBALL_KEY")
BASE = os.getenv("API_FOOTBALL_BASE", "https://v3.football.api-sports.io")
RETRIES_API = int(os.getenv("API_FOOTBALL_RETRIES", "3"))
TIMEOUT_API = int(os.getenv("API_FOOTBALL_TIMEOUT", "10"))

HEADERS = {}
if API_KEY and API_KEY.strip() not in {"", "tu_api_key"}:
    HEADERS = {
        "x-apisports-key": API_KEY,
        "x-rapidapi-host": "v3.football.api-sports.io",
    }
else:
    API_KEY = None

log = logging.getLogger(__name__)

def _simulate_enabled() -> bool:
    return os.getenv("API_FOOTBALL_SIMULATE", "false").lower() == "true"

def _parse_retry_after(value: object) -> Optional[int]:
    if value is None:
        return None
    try:
        seconds = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    return max(seconds, 0)

def _truncate_text(value: object, max_chars: int = 2000) -> str:
    if value is None:
        return ""
    return str(value)[:max_chars]

def _get(
    endpoint: str,
    params: Dict[str, Any],
    cache_key: Optional[str] = None,
    ttl: int = 3600,
) -> Dict[str, Any]:
    """Petición genérica a API-Football con caching + retries."""
    if not API_KEY:
        if _simulate_enabled():
            log.warning(
                "API_FOOTBALL_KEY no configurada. API_FOOTBALL_SIMULATE=true => respuesta vacía para %s.",
                endpoint,
            )
            return {"response": []}
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "API_FOOTBALL_KEY no está configurada. "
                "Configurala o seteá API_FOOTBALL_SIMULATE=true para modo simulado."
            ),
        )

    # Cache (si aplica)
    if cache_key:
        cached = get_cached_data(cache_key, ttl)
        if cached:
            return {"response": cached}

    url = f"{BASE.rstrip('/')}/{endpoint}"

    last_exc: Optional[Exception] = None
    for attempt in range(RETRIES_API):
        try:
            r = requests.get(url, headers=HEADERS, params=params, timeout=TIMEOUT_API)

            if r.status_code == 429:
                retry_after = _parse_retry_after(getattr(r, "headers", {}).get("Retry-After"))
                wait = retry_after if retry_after is not None else (2 ** attempt)
                last_exc = RuntimeError("Rate limit API-Football (HTTP 429).")
                log.warning(
                    "⏳ Rate limit API-Football (429). Reintentando en %ss (intento %s/%s).",
                    wait,
                    attempt + 1,
                    RETRIES_API,
                )
                time.sleep(wait)
                continue

            if 500 <= r.status_code < 600:
                wait = 2 ** attempt
                body = _truncate_text(getattr(r, "text", "")).strip()
                last_exc = RuntimeError(f"API-Football error HTTP {r.status_code}: {body}")
                log.warning(
                    "⚠️ Error API-Football %s. Reintentando en %ss (intento %s/%s).",
                    r.status_code,
                    wait,
                    attempt + 1,
                    RETRIES_API,
                )
                time.sleep(wait)
                continue

            # Log de errores claros
            if r.status_code == 403:
                log.error("❌ Acceso denegado (403). Verificá tu API Key o plan. URL: %s", r.url)
            elif r.status_code == 401:
                log.error("❌ API Key inválida (401 Unauthorized). Revisá tu clave en el dashboard.")
            elif r.status_code >= 400:
                log.error("⚠️ Error HTTP %s: %s", r.status_code, r.text)

            r.raise_for_status()
            data = r.json()

            # Guardar cache (si aplica)
            if cache_key:
                set_cached_data(cache_key, data.get("response", []))

            return data

        except requests.exceptions.HTTPError as exc:
            # 4xx (excepto 429) no son retryables; devolver error limpio.
            resp = getattr(exc, "response", None)
            code = getattr(resp, "status_code", None)
            body = _truncate_text(getattr(resp, "text", "")).strip()
            if code in (401, 403):
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail=f"API-Football no autorizado (HTTP {code}). Revisá API_FOOTBALL_KEY/plan.",
                ) from exc
            if code is not None:
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail=f"API-Football error HTTP {code}: {body}",
                ) from exc
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="API-Football no disponible.",
            ) from exc

        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            log.warning(
                "Error API-Football endpoint=%s intento %s/%s params=%s error=%s",
                endpoint, attempt + 1, RETRIES_API, params, exc,
            )
            time.sleep(2 ** attempt)

    # si agotó retries
    if last_exc:
        if isinstance(last_exc, HTTPException):
            raise last_exc
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"API-Football no disponible: {last_exc}",
        ) from last_exc
    raise HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="API-Football no disponible.",
    )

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

def obtener_competiciones() -> List[Dict[str, Any]]:
    """Devuelve lista de ligas/competiciones."""
    data = _get("leagues", params={}, cache_key="competitions", ttl=24 * 3600)
    return data.get("response", [])

def obtener_fixtures_por_liga_y_fecha(league_id: str, date: str) -> List[Dict[str, Any]]:
    """Devuelve fixtures por liga y fecha."""
    cache_key = f"matches_{league_id}_{date}"
    data = _get("fixtures", params={"league": league_id, "date": date}, cache_key=cache_key, ttl=3600)
    return data.get("response", [])

def obtener_team_statistics(team_id: str, league_id: str, season: str) -> Dict[str, Any]:
    """Devuelve estadísticas de un equipo para liga + season."""
    cache_key = f"team_stats_{league_id}_{season}_{team_id}"
    data = _get(
        "teams/statistics",
        params={"league": league_id, "season": season, "team": team_id},
        cache_key=cache_key,
        ttl=3600,
    )
    # en este endpoint la response suele ser dict
    return data.get("response", {}) or {}
