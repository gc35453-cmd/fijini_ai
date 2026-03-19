# backend/agents/cache.py
"""Redis-backed debate cache with dynamic TTL.

Cache key format: debate:v{sys_hash}:{fixture_id}:{odds_hash}
TTL formula:      max(60, min(14400, mins_to_ko * 60))

The odds_hash component ensures automatic invalidation when market odds move.
"""
from __future__ import annotations

import hashlib
import json
import logging
import time
from datetime import datetime, timezone
from typing import Optional, Union

from backend.agents.schemas import ConsensusResult, MarketType, NoBetSignal

logger = logging.getLogger(__name__)

# System version — bump when schemas or logic change to invalidate all caches.
SYS_VERSION = "1"


def compute_cache_key(
    fixture_id: int,
    market_id: MarketType,
    decimal_odds: float,
) -> str:
    """Build a deterministic cache key including an odds hash.

    Key format: ``debate:v{sys_hash}:{fixture_id}:{market_id}:{odds_hash}``
    """
    odds_hash = hashlib.sha256(
        f"{decimal_odds:.4f}".encode()
    ).hexdigest()[:8]
    return f"debate:v{SYS_VERSION}:{fixture_id}:{int(market_id)}:{odds_hash}"


def compute_ttl(kickoff_utc: Optional[datetime]) -> int:
    """Dynamic TTL based on proximity to kickoff.

    Formula: max(60, min(14400, mins_to_ko * 60))

    Returns TTL in seconds. Defaults to 14400 (4h) if kickoff unknown.
    """
    if kickoff_utc is None:
        return 14400

    now = datetime.now(timezone.utc)
    delta = kickoff_utc - now
    mins_to_ko = max(0, delta.total_seconds() / 60)
    ttl = max(60, min(14400, int(mins_to_ko * 60)))
    return ttl


def cache_get(
    redis_client,
    cache_key: str,
) -> Optional[Union[ConsensusResult, NoBetSignal]]:
    """Retrieve a cached debate result, if available."""
    if redis_client is None:
        return None
    try:
        raw = redis_client.get(cache_key)
        if raw is None:
            return None
        data = json.loads(raw)
        kind = data.get("_type")
        # Use strict=False to allow JSON-native types (int→enum, str→datetime).
        if kind == "NoBetSignal":
            return NoBetSignal.model_validate(data["payload"], strict=False)
        return ConsensusResult.model_validate(data["payload"], strict=False)
    except Exception:
        logger.debug("cache_get failed for key=%s", cache_key, exc_info=True)
        return None


def invalidate_fixture_cache(
    redis_client,
    fixture_id: int,
) -> int:
    """Delete all cached debate results for a given fixture.

    Scans for keys matching ``debate:v*:{fixture_id}:*`` and deletes them.
    Returns the number of keys deleted.
    """
    if redis_client is None:
        return 0
    try:
        pattern = f"debate:v*:{fixture_id}:*"
        keys = list(redis_client.scan_iter(match=pattern))
        if keys:
            redis_client.delete(*keys)
            logger.info(
                "Invalidated %d cache keys for fixture_id=%d", len(keys), fixture_id,
            )
        return len(keys)
    except Exception:
        logger.debug(
            "invalidate_fixture_cache failed for fixture_id=%d",
            fixture_id,
            exc_info=True,
        )
        return 0


def cache_set(
    redis_client,
    cache_key: str,
    result: Union[ConsensusResult, NoBetSignal],
    ttl: int,
) -> None:
    """Store a debate result in cache with the given TTL."""
    if redis_client is None:
        return
    try:
        kind = "NoBetSignal" if isinstance(result, NoBetSignal) else "ConsensusResult"
        payload = json.dumps({
            "_type": kind,
            "payload": result.model_dump(mode="json"),
        })
        redis_client.setex(cache_key, ttl, payload)
    except Exception:
        logger.debug("cache_set failed for key=%s", cache_key, exc_info=True)
