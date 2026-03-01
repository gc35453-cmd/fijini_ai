# backend/services/api_football_service.py
import logging
import os
import time
from typing import Any, Dict, Iterable, List, Optional, Tuple

import requests
from fastapi import HTTPException, status

from backend.services import api_cache_sqlite as api_cache
from backend.utils import get_cached_data, set_cached_data
from scripts.papertrade_bundesliga_value_signals import is_final_status

BASE = os.getenv("API_FOOTBALL_BASE", "https://v3.football.api-sports.io")
RETRIES_API = int(os.getenv("API_FOOTBALL_RETRIES", "3"))
TIMEOUT_API = int(os.getenv("API_FOOTBALL_TIMEOUT", "10"))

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


def _get_api_key() -> str:
    key = (os.getenv("API_FOOTBALL_KEY") or "").strip()
    if not key or key == "tu_api_key":
        raise ValueError("API_FOOTBALL_KEY not configured")
    return key


def _masked_key_hint(key: str) -> str:
    clean = str(key).strip()
    key_len = len(clean)
    key_last4 = clean[-4:] if clean else ""
    return f"key_len={key_len} key_last4={key_last4}"


def has_api_key_configured() -> bool:
    try:
        _get_api_key()
        return True
    except ValueError:
        return False


def _request_headers(api_key: Optional[str] = None) -> Dict[str, str]:
    resolved_key = api_key or _get_api_key()
    return {
        "x-apisports-key": resolved_key,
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
    """Synchronous HTTP request with blocking retries (time.sleep).

    WARNING: This function blocks the calling thread during retries
    (up to ~15 s with default settings).  It is safe to call from background
    pipeline threads but will freeze the single-worker uvicorn process if
    invoked from an API handler (e.g. /papertrade/sync-odds,
    /papertrade/sync-results — both admin-only).
    """
    try:
        api_key = _get_api_key()
    except ValueError:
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
    headers = _request_headers(api_key)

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
                safe_hint = _masked_key_hint(api_key)
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail=f"API-Football no autorizado (HTTP {code}). Revisá API_FOOTBALL_KEY/plan. {safe_hint}",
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

    log.error(
        "API-Football exhausted %s retries for endpoint=%s params=%s last_error=%s",
        RETRIES_API, endpoint, params, last_exc,
    )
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


def _fixture_status_short(fixture: Dict[str, Any]) -> str:
    status_short = fixture.get("fixture", {}).get("status", {}).get("short")
    return str(status_short).strip().upper() if status_short is not None else ""


def _all_fixtures_final(fixtures: List[Dict[str, Any]]) -> bool:
    if not fixtures:
        return False
    return all(is_final_status(_fixture_status_short(item)) for item in fixtures)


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


def _extract_api_errors(payload: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(payload, dict):
        return None
    errors = payload.get("errors")
    if not isinstance(errors, dict) or not errors:
        return None

    normalized: Dict[str, Any] = {}
    for key, value in errors.items():
        if value in ("", None, [], {}):
            continue
        normalized[str(key)] = value
    return normalized or None


def _normalize_paging(payload: Any) -> Dict[str, Optional[int]]:
    if not isinstance(payload, dict):
        return {
            "current": None,
            "total": None,
        }

    paging = payload.get("paging")
    if not isinstance(paging, dict):
        return {
            "current": None,
            "total": None,
        }

    current_raw = paging.get("current")
    total_raw = paging.get("total")

    current: Optional[int]
    total: Optional[int]
    try:
        current = int(current_raw) if current_raw is not None else None
    except (TypeError, ValueError):
        current = None
    try:
        total = int(total_raw) if total_raw is not None else None
    except (TypeError, ValueError):
        total = None

    if current is not None and current <= 0:
        current = None
    if total is not None and total <= 0:
        total = None

    return {
        "current": current,
        "total": total,
    }


def _chunked(values: List[int], size: int) -> Iterable[List[int]]:
    for i in range(0, len(values), size):
        yield values[i:i + size]


def _fetch_fixtures_by_ids_chunk_meta(chunk_ids: List[int]) -> Dict[str, Any]:
    if not chunk_ids:
        return {
            "fixtures": [],
            "api_calls": 0,
            "rate_limited": False,
            "api_error": None,
        }
    if len(chunk_ids) > 20:
        raise ValueError("Internal error: chunk_ids length must be <= 20")

    params = {"ids": "-".join(str(fid) for fid in chunk_ids)}
    cached = api_cache.get_cached_response(
        provider=api_cache.PROVIDER_API_FOOTBALL,
        path="fixtures",
        params=params,
    )
    if cached is not None:
        cached_payload = cached.get("response", {})
        cached_errors = _extract_api_errors(cached_payload)
        if cached_errors:
            return {
                "fixtures": [],
                "api_calls": 0,
                "rate_limited": False,
                "api_error": {
                    "reason": "api_response_errors",
                    "detail": "API-Football returned errors for fixtures by ids.",
                    "errors": cached_errors,
                    "source": "cache",
                },
            }

        response_fixtures: List[Dict[str, Any]] = []
        if isinstance(cached_payload, dict):
            payload_fixtures = cached_payload.get("response", [])
            if isinstance(payload_fixtures, list):
                response_fixtures = payload_fixtures
        return {
            "fixtures": response_fixtures,
            "api_calls": 0,
            "rate_limited": False,
            "api_error": None,
        }

    data, status_code, headers = _request_json("fixtures", params)
    api_errors = _extract_api_errors(data)
    if api_errors:
        # Keep failures for a few seconds to avoid rapid retries on repeated bad requests.
        api_cache.set_cached_response(
            provider=api_cache.PROVIDER_API_FOOTBALL,
            path="fixtures",
            params=params,
            response=data if isinstance(data, dict) else {"response": [], "errors": api_errors},
            status_code=int(status_code),
            headers=headers,
            ttl_seconds=5,
        )
        return {
            "fixtures": [],
            "api_calls": 1,
            "rate_limited": _remaining_below_threshold(headers),
            "api_error": {
                "reason": "api_response_errors",
                "detail": "API-Football returned errors for fixtures by ids.",
                "errors": api_errors,
                "source": "network",
            },
        }

    response_fixtures = data.get("response", []) if isinstance(data, dict) else []
    if not isinstance(response_fixtures, list):
        response_fixtures = []
    ttl = api_cache.TTL_FT_SECONDS if _all_fixtures_final(response_fixtures) else api_cache.TTL_LIVE_SECONDS
    api_cache.set_cached_response(
        provider=api_cache.PROVIDER_API_FOOTBALL,
        path="fixtures",
        params=params,
        response=data if isinstance(data, dict) else {"response": []},
        status_code=int(status_code),
        headers=headers,
        ttl_seconds=int(ttl),
    )

    return {
        "fixtures": response_fixtures,
        "api_calls": 1,
        "rate_limited": _remaining_below_threshold(headers),
        "api_error": None,
    }


def fetch_fixtures_by_ids_meta(ids: List[int]) -> Dict[str, Any]:
    normalized_ids: List[int] = []
    seen: set[int] = set()
    for raw_id in ids:
        try:
            fixture_id = int(raw_id)
        except (TypeError, ValueError):
            continue
        if fixture_id <= 0 or fixture_id in seen:
            continue
        seen.add(fixture_id)
        normalized_ids.append(fixture_id)

    unique_ids = sorted(normalized_ids)

    if not unique_ids:
        return {
            "fixtures": [],
            "api_calls": 0,
            "rate_limited": False,
            "api_error": None,
        }

    fixtures: List[Dict[str, Any]] = []
    api_calls = 0
    rate_limited = False

    for chunk_index, chunk_ids in enumerate(_chunked(unique_ids, 20), start=1):
        chunk_out = _fetch_fixtures_by_ids_chunk_meta(chunk_ids)
        api_calls += int(chunk_out.get("api_calls", 0))
        rate_limited = rate_limited or bool(chunk_out.get("rate_limited", False))

        raw_chunk_error = chunk_out.get("api_error")
        if isinstance(raw_chunk_error, dict) and raw_chunk_error:
            chunk_error = dict(raw_chunk_error)
            chunk_error.setdefault("chunk_index", int(chunk_index))
            chunk_error.setdefault("chunk_ids", list(chunk_ids))
            chunk_error.setdefault("chunk_ids_param", "-".join(str(fid) for fid in chunk_ids))
            return {
                "fixtures": fixtures,
                "api_calls": api_calls,
                "rate_limited": rate_limited,
                "api_error": chunk_error,
            }

        chunk_fixtures = chunk_out.get("fixtures")
        if isinstance(chunk_fixtures, list):
            fixtures.extend(chunk_fixtures)

        if rate_limited:
            break

    return {
        "fixtures": fixtures,
        "api_calls": api_calls,
        "rate_limited": rate_limited,
        "api_error": None,
    }


def fetch_fixtures_by_ids(ids: List[int]) -> List[Dict[str, Any]]:
    out = fetch_fixtures_by_ids_meta(ids)
    return out["fixtures"]


def fetch_fixtures_by_league_season_meta(
    league_id: int,
    season: int,
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
    page: Optional[int] = None,
    status: Optional[str] = None,
) -> Dict[str, Any]:
    try:
        normalized_league_id = int(league_id)
    except (TypeError, ValueError) as exc:
        raise ValueError("league_id must be a positive integer") from exc
    if normalized_league_id <= 0:
        raise ValueError("league_id must be a positive integer")

    try:
        normalized_season = int(season)
    except (TypeError, ValueError) as exc:
        raise ValueError("season must be a positive integer") from exc
    if normalized_season <= 0:
        raise ValueError("season must be a positive integer")

    params: Dict[str, Any] = {
        "league": normalized_league_id,
        "season": normalized_season,
    }
    if from_date is not None:
        params["from"] = str(from_date)
    if to_date is not None:
        params["to"] = str(to_date)
    if status is not None:
        params["status"] = str(status)

    try:
        data, _, headers = _request_json("fixtures", params)
    except HTTPException as exc:
        return {
            "fixtures": [],
            "api_calls": 1,
            "rate_limited": False,
            "api_error": {
                "reason": "http_error",
                "detail": str(exc.detail),
            },
            "paging": {
                "current": None,
                "total": None,
            },
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "fixtures": [],
            "api_calls": 1,
            "rate_limited": False,
            "api_error": {
                "reason": "request_exception",
                "detail": str(exc),
            },
            "paging": {
                "current": None,
                "total": None,
            },
        }

    api_errors = _extract_api_errors(data)
    paging = _normalize_paging(data)
    if api_errors:
        return {
            "fixtures": [],
            "api_calls": 1,
            "rate_limited": _remaining_below_threshold(headers),
            "api_error": {
                "reason": "api_response_errors",
                "detail": "API-Football returned errors for fixtures by league and season.",
                "errors": api_errors,
                "source": "network",
            },
            "paging": paging,
        }

    fixtures = data.get("response", []) if isinstance(data, dict) else []
    if not isinstance(fixtures, list):
        fixtures = []

    return {
        "fixtures": fixtures,
        "api_calls": 1,
        "rate_limited": _remaining_below_threshold(headers),
        "api_error": None,
        "paging": paging,
    }


def fetch_odds_by_fixture_meta(fixture_id: int, bookmaker_id: Optional[int] = None) -> Dict[str, Any]:
    try:
        normalized_fixture_id = int(fixture_id)
    except (TypeError, ValueError) as exc:
        raise ValueError("fixture_id must be a positive integer") from exc
    if normalized_fixture_id <= 0:
        raise ValueError("fixture_id must be a positive integer")

    params = {"fixture": normalized_fixture_id}
    if bookmaker_id is not None:
        params["bookmaker"] = int(bookmaker_id)
    try:
        data, _, headers = _request_json("odds", params)
    except HTTPException as exc:
        return {
            "payload": {"response": []},
            "api_calls": 1,
            "rate_limited": False,
            "api_error": {
                "reason": "http_error",
                "detail": str(exc.detail),
            },
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "payload": {"response": []},
            "api_calls": 1,
            "rate_limited": False,
            "api_error": {
                "reason": "request_exception",
                "detail": str(exc),
            },
        }

    api_errors = _extract_api_errors(data)
    if api_errors:
        return {
            "payload": data if isinstance(data, dict) else {"response": []},
            "api_calls": 1,
            "rate_limited": _remaining_below_threshold(headers),
            "api_error": {
                "reason": "api_response_errors",
                "detail": "API-Football returned errors for odds by fixture.",
                "errors": api_errors,
                "source": "network",
            },
        }

    payload = data if isinstance(data, dict) else {"response": []}
    if not isinstance(payload.get("response"), list):
        payload = {"response": []}
    return {
        "payload": payload,
        "api_calls": 1,
        "rate_limited": _remaining_below_threshold(headers),
        "api_error": None,
    }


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
