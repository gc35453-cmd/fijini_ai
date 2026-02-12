from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
import sqlite3
from typing import Any, Dict, Optional

from backend import database

PROVIDER_API_FOOTBALL = "api_football"
TTL_FT_SECONDS = int(os.getenv("API_FOOTBALL_CACHE_TTL_FT_SECONDS", "86400"))
TTL_LIVE_SECONDS = int(os.getenv("API_FOOTBALL_CACHE_TTL_LIVE_SECONDS", "60"))


def _database_path() -> str:
    return os.getenv("DATABASE_PATH", database.DATABASE_PATH)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _utc_to_z(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _parse_utc(text: str) -> datetime:
    return datetime.fromisoformat(str(text).replace("Z", "+00:00")).astimezone(timezone.utc)


def ensure_api_cache_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS api_cache (
            cache_key TEXT PRIMARY KEY,
            provider TEXT NOT NULL,
            path TEXT NOT NULL,
            params_json TEXT NOT NULL,
            response_json TEXT NOT NULL,
            status_code INTEGER NOT NULL,
            headers_json TEXT,
            fetched_at_utc TEXT NOT NULL,
            expires_at_utc TEXT NOT NULL
        )
        """
    )


def normalize_params_json(params: Dict[str, Any]) -> str:
    normalized = {str(k): params[k] for k in sorted(params.keys(), key=lambda x: str(x))}
    return json.dumps(normalized, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def make_cache_key(provider: str, path: str, params_json: str) -> str:
    digest_input = f"{provider}|{path}|{params_json}".encode("utf-8")
    return hashlib.sha256(digest_input).hexdigest()


def get_cached_response(
    provider: str,
    path: str,
    params: Dict[str, Any],
) -> Optional[Dict[str, Any]]:
    params_json = normalize_params_json(params)
    cache_key = make_cache_key(provider=provider, path=path, params_json=params_json)
    now_utc = _utc_now()

    with sqlite3.connect(_database_path()) as conn:
        ensure_api_cache_table(conn)
        row = conn.execute(
            """
            SELECT response_json, status_code, headers_json, expires_at_utc
            FROM api_cache
            WHERE cache_key = ?
            """,
            (cache_key,),
        ).fetchone()

        if not row:
            return None

        expires_at = _parse_utc(str(row[3]))
        if expires_at <= now_utc:
            conn.execute("DELETE FROM api_cache WHERE cache_key = ?", (cache_key,))
            conn.commit()
            return None

        response = json.loads(str(row[0]))
        headers = json.loads(str(row[2])) if row[2] else {}
        return {
            "cache_key": cache_key,
            "response": response,
            "status_code": int(row[1]),
            "headers": headers if isinstance(headers, dict) else {},
            "expires_at_utc": str(row[3]),
        }


def set_cached_response(
    provider: str,
    path: str,
    params: Dict[str, Any],
    response: Dict[str, Any],
    status_code: int,
    headers: Optional[Dict[str, Any]],
    ttl_seconds: int,
) -> None:
    params_json = normalize_params_json(params)
    cache_key = make_cache_key(provider=provider, path=path, params_json=params_json)
    fetched_at = _utc_now()
    ttl = max(0, int(ttl_seconds))
    expires_at = fetched_at + timedelta(seconds=ttl)

    with sqlite3.connect(_database_path()) as conn:
        ensure_api_cache_table(conn)
        conn.execute(
            """
            INSERT INTO api_cache (
                cache_key,
                provider,
                path,
                params_json,
                response_json,
                status_code,
                headers_json,
                fetched_at_utc,
                expires_at_utc
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(cache_key) DO UPDATE SET
                response_json = excluded.response_json,
                status_code = excluded.status_code,
                headers_json = excluded.headers_json,
                fetched_at_utc = excluded.fetched_at_utc,
                expires_at_utc = excluded.expires_at_utc
            """,
            (
                cache_key,
                str(provider),
                str(path),
                params_json,
                json.dumps(response, sort_keys=True, separators=(",", ":"), ensure_ascii=True),
                int(status_code),
                json.dumps(headers or {}, sort_keys=True, separators=(",", ":"), ensure_ascii=True),
                _utc_to_z(fetched_at),
                _utc_to_z(expires_at),
            ),
        )
        conn.commit()
