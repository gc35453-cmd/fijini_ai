# backend/services/api_football_service.py
import logging
import os
import time
from typing import Any, Dict, Iterable, List, Optional, Tuple

import requests
from fastapi import HTTPException, status

from backend.services import api_cache_sqlite as api_cache
from backend.utils import get_cached_data, set_cached_data

API_KEY = os.getenv("API_FOOTBALL_KEY")
BASE = os.getenv("API_FOOTBALL_BASE", "https://v3.football.api-sports.io")
RETRIES_API = int(os.getenv("API_FOOTBALL_RETRIES", "3"))
TIMEOUT_API = int(os.getenv("API_FOOTBALL_TIMEOUT", "10"))

HEADERS: Dict[str, str] = {}
if API_KEY and API_KEY.strip() not in {"", "tu_api_key"}:
    HEADERS = {
        "x-apisports-key": API_KEY,
        "x-rapidapi-host": "v3.football.api-sports.io",
    }
else:
    API_KEY = None

RATE_LIMIT_DAILY_HEADERS = [
    "x-ratelimit-requests-remaining",
    "x-ratelimit-remaining",
    "x-ratelimit-day-remaining",
    "x-ratelimit-daily-remaining",
]
RATE_LIMIT_MINUTE_HEADERS = [
    "x-ratelimit-minute-remaining",
    "x-ratelimit-requests-minute-remaining",
    "x-ratelimit-remaining-minute",
]

log = logging.getLogger(__name__)


def _simulate_enabled() -> bool:
    return os.getenv("API_FOOTBALL_SIMULATE", "false").lower() == "true"


def has_api_key_configured() -> bool:
    if API_KEY is None:
        return False
    return str(API_KEY).strip() not in {"", "tu_api_key"}


def _request_headers() -> Dict[str, str]:
    if HEADERS:
        return dict(HEADERS)
    cleaned = str(API_KEY).strip() if API_KEY is not None else ""
    if not cleaned or cleaned == "tu_api_key":
        return {}
    return {
        "x-apisports-key": cleaned,
        "x-rapidapi-host": "v3.football.api-sports.io",
    }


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


def _headers_to_dict(headers: Any) -> Dict[str, str]:
    if headers is None:
        return {}
    if isinstance(headers, dict):
        return {str(k): str(v) for k, v in headers.items()}
    try:
        return {str(k): str(v) for k, v in headers.items()}
    except Exception:  # noqa: BLE001
        return {}


def _request_json(endpoint: str, params: Dict[str, Any]) -> Tuple[Dict[str, Any], int, Dict[str, str]]:
    if not has_api_key_configured():
        if _simulate_enabled():
            log.warning(
                "API_FOOTBALL_KEY no configurada. API_FOOTBALL_SIMULATE=true => respuesta vacía para %s.",
                endpoint,
            )
            return {"response": []}, 200, {}
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "API_FOOTBALL_KEY no está configurada. "
                "Configurala o seteá API_FOOTBALL_SIMULATE=true para modo simulado."
            ),
        )

    url = f"{BASE.rstrip('/')}/{endpoint}"
    headers = _request_headers()

    last_exc: Optional[Exception] = None
    for attempt in range(RETRIES_API):
        try:
            r = requests.get(url, headers=headers, params=params, timeout=TIMEOUT_API)
            headers_dict = _headers_to_dict(getattr(r, "headers", {}))

            if r.status_code == 429:
                retry_after = _parse_retry_after(headers_dict.get("Retry-After") or headers_dict.get("retry-after"))
                wait = retry_after if retry_after is not None else (2 ** attempt)
                last_exc = RuntimeError("Rate limit API-Football (HTTP 429).")
                log.warning(
                    "Rate limit API-Football (429). Reintentando en %ss (intento %s/%s).",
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
                    "Error API-Football %s. Reintentando en %ss (intento %s/%s).",
                    r.status_code,
                    wait,
                    attempt + 1,
                    RETRIES_API,
                )
                time.sleep(wait)
                continue

            if r.status_code == 403:
                log.error("Acceso denegado (403). Verificá tu API Key o plan. URL: %s", r.url)
            elif r.status_code == 401:
                log.error("API Key inválida (401 Unauthorized). Revisá tu clave en el dashboard.")
            elif r.status_code >= 400:
                log.error("Error HTTP %s: %s", r.status_code, r.text)

            r.raise_for_status()
            data = r.json()
            return data, int(r.status_code), headers_dict

        except requests.exceptions.HTTPError as exc:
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


def _get(
    endpoint: str,
    params: Dict[str, Any],
    cache_key: Optional[str] = None,
    ttl: int = 3600,
) -> Dict[str, Any]:
    """Petición genérica a API-Football con caching + retries."""
    if cache_key:
        cached = get_cached_data(cache_key, ttl)
        if cached:
            return {"response": cached}

    data, _, _ = _request_json(endpoint, params)

    if cache_key:
        set_cached_data(cache_key, data.get("response", []))

    return data


def _chunked(values: List[int], size: int) -> Iterable[List[int]]:
    for i in range(0, len(values), size):
        yield values[i:i + size]


def _fixture_status_short(fixture: Dict[str, Any]) -> str:
    status_short = fixture.get("fixture", {}).get("status", {}).get("short")
    return str(status_short).strip().upper() if status_short is not None else ""


def _all_fixtures_ft(fixtures: List[Dict[str, Any]]) -> bool:
    if not fixtures:
        return False
    return all(_fixture_status_short(item) == "FT" for item in fixtures)


def _header_int(headers: Dict[str, str], candidates: List[str]) -> Optional[int]:
    if not headers:
        return None
    lowered = {str(k).lower(): v for k, v in headers.items()}
    for key in candidates:
        raw = lowered.get(key.lower())
        if raw is None:
            continue
        try:
            return int(str(raw).strip())
        except (TypeError, ValueError):
            continue
    return None


def _remaining_below_threshold(headers: Dict[str, str]) -> bool:
    if not headers:
        return False
    min_daily_remaining = int(os.getenv("API_FOOTBALL_MIN_DAILY_REMAINING", "200"))
    min_minute_remaining = int(os.getenv("API_FOOTBALL_MIN_MINUTE_REMAINING", "10"))

    daily_remaining = _header_int(headers, RATE_LIMIT_DAILY_HEADERS)
    minute_remaining = _header_int(headers, RATE_LIMIT_MINUTE_HEADERS)

    if daily_remaining is not None and daily_remaining < min_daily_remaining:
        return True
    if minute_remaining is not None and minute_remaining < min_minute_remaining:
        return True
    return False


def fetch_fixtures_by_ids_meta(ids: List[int]) -> Dict[str, Any]:
    unique_ids: List[int] = []
    seen: set[int] = set()
    for raw_id in ids:
        try:
            fixture_id = int(raw_id)
        except (TypeError, ValueError):
            continue
        if fixture_id <= 0 or fixture_id in seen:
            continue
        seen.add(fixture_id)
        unique_ids.append(fixture_id)

    if not unique_ids:
        return {
            "fixtures": [],
            "api_calls": 0,
            "rate_limited": False,
        }

    fixtures: List[Dict[str, Any]] = []
    api_calls = 0
    rate_limited = False

    for batch_ids in _chunked(unique_ids, 20):
        params = {"ids": ",".join(str(fid) for fid in batch_ids)}
        cached = api_cache.get_cached_response(
            provider=api_cache.PROVIDER_API_FOOTBALL,
            path="fixtures",
            params=params,
        )
        if cached is not None:
            cached_payload = cached.get("response", {})
            if isinstance(cached_payload, dict):
                fixtures.extend(cached_payload.get("response", []) or [])
            continue

        if rate_limited:
            break

        data, status_code, headers = _request_json("fixtures", params)
        api_calls += 1
        response_fixtures = data.get("response", []) if isinstance(data, dict) else []
        ttl = api_cache.TTL_FT_SECONDS if _all_fixtures_ft(response_fixtures) else api_cache.TTL_LIVE_SECONDS
        api_cache.set_cached_response(
            provider=api_cache.PROVIDER_API_FOOTBALL,
            path="fixtures",
            params=params,
            response=data if isinstance(data, dict) else {"response": []},
            status_code=int(status_code),
            headers=headers,
            ttl_seconds=int(ttl),
        )
        fixtures.extend(response_fixtures)

        if _remaining_below_threshold(headers):
            rate_limited = True
            break

    return {
        "fixtures": fixtures,
        "api_calls": api_calls,
        "rate_limited": rate_limited,
    }


def fetch_fixtures_by_ids(ids: List[int]) -> List[Dict[str, Any]]:
    out = fetch_fixtures_by_ids_meta(ids)
    return out["fixtures"]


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
    return data.get("response", {}) or {}
