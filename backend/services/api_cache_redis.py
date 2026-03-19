# backend/services/api_cache_redis.py
"""Redis-backed API response cache with native TTL expiration.

Drop-in replacement for api_cache_sqlite. Keys are SHA-256 hashes of
provider|path|params — identical to the SQLite variant — prefixed with
``apicache:`` for easy namespace separation from the debate cache.

Graceful degradation: when ``redis_client`` is ``None`` every function
becomes a no-op (cache miss / silent set), so callers never need to
guard against Redis being unavailable.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

PROVIDER_API_FOOTBALL = "api_football"
TTL_FT_SECONDS = int(os.getenv("API_FOOTBALL_CACHE_TTL_FT_SECONDS", "86400"))
TTL_LIVE_SECONDS = int(os.getenv("API_FOOTBALL_CACHE_TTL_LIVE_SECONDS", "60"))

_KEY_PREFIX = "apicache:"

# ---------------------------------------------------------------------------
# Module-level Redis client (lazy singleton)
# ---------------------------------------------------------------------------
_redis_client = None
_redis_initialised = False


def _get_redis_client():
    """Return the module-level Redis client, creating it on first call."""
    global _redis_client, _redis_initialised
    if _redis_initialised:
        return _redis_client
    _redis_initialised = True
    url = os.getenv("REDIS_URL")
    if not url:
        return None
    try:
        import redis
        _redis_client = redis.from_url(url, decode_responses=True)
        _redis_client.ping()
    except Exception:
        logger.debug("Redis unavailable for API cache, running without cache")
        _redis_client = None
    return _redis_client


def set_redis_client(client) -> None:
    """Inject a Redis client (or fakeredis) for testing."""
    global _redis_client, _redis_initialised
    _redis_client = client
    _redis_initialised = True


def reset_redis_client() -> None:
    """Reset the lazy singleton (useful in test teardown)."""
    global _redis_client, _redis_initialised
    _redis_client = None
    _redis_initialised = False


# ---------------------------------------------------------------------------
# Key helpers (same logic as api_cache_sqlite)
# ---------------------------------------------------------------------------

def normalize_params_json(params: Dict[str, Any]) -> str:
    normalized = {str(k): params[k] for k in sorted(params.keys(), key=lambda x: str(x))}
    return json.dumps(normalized, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def make_cache_key(provider: str, path: str, params_json: str) -> str:
    digest_input = f"{provider}|{path}|{params_json}".encode("utf-8")
    return _KEY_PREFIX + hashlib.sha256(digest_input).hexdigest()


# ---------------------------------------------------------------------------
# Public API — same signatures as api_cache_sqlite
# ---------------------------------------------------------------------------

def get_cached_response(
    provider: str,
    path: str,
    params: Dict[str, Any],
) -> Optional[Dict[str, Any]]:
    client = _get_redis_client()
    if client is None:
        return None

    params_json = normalize_params_json(params)
    cache_key = make_cache_key(provider=provider, path=path, params_json=params_json)

    try:
        raw = client.get(cache_key)
        if raw is None:
            return None
        data = json.loads(raw)
        return {
            "cache_key": cache_key,
            "response": data.get("response", {}),
            "status_code": data.get("status_code", 200),
            "headers": data.get("headers", {}),
        }
    except Exception:
        logger.debug("api_cache_redis get failed key=%s", cache_key, exc_info=True)
        return None


def set_cached_response(
    provider: str,
    path: str,
    params: Dict[str, Any],
    response: Dict[str, Any],
    status_code: int,
    headers: Optional[Dict[str, Any]],
    ttl_seconds: int,
) -> None:
    client = _get_redis_client()
    if client is None:
        return

    params_json = normalize_params_json(params)
    cache_key = make_cache_key(provider=provider, path=path, params_json=params_json)
    ttl = max(1, int(ttl_seconds))

    payload = json.dumps({
        "response": response,
        "status_code": int(status_code),
        "headers": headers or {},
    }, sort_keys=True, separators=(",", ":"), ensure_ascii=True)

    try:
        client.setex(cache_key, ttl, payload)
    except Exception:
        logger.debug("api_cache_redis set failed key=%s", cache_key, exc_info=True)
