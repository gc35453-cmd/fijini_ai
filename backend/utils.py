import sqlite3
import logging
from datetime import date, datetime, timedelta, timezone
import json
import time
from typing import Any, Optional
import os
import jwt
from fastapi import HTTPException, status

import pandas as pd

from backend.database import DATABASE_PATH

SECRET_KEY = os.getenv("SECRET_KEY")
ALGORITHM = os.getenv("ALGORITHM", "HS256")

logger = logging.getLogger(__name__)

_LEVELS = {
    "DEBUG": logging.DEBUG,
    "INFO": logging.INFO,
    "WARNING": logging.WARNING,
    "ERROR": logging.ERROR,
    "CRITICAL": logging.CRITICAL,
}

def ensure_datetime(value: object) -> datetime:
    """Coerce a value to datetime; return UTC now as fallback."""
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            pass
    return datetime.now(timezone.utc)


def safe_float(value: object, default: float = 0.0) -> float:
    """Coerce a value to float; return default on failure."""
    try:
        return float(value)
    except (TypeError, ValueError):
        return float(default)


def _require_secret_key() -> str:
    secret = os.getenv("SECRET_KEY")
    if secret and secret.strip():
        return secret
    if SECRET_KEY and str(SECRET_KEY).strip():
        return str(SECRET_KEY)
    raise RuntimeError(
        "SECRET_KEY no está configurada. Definila como variable de entorno (por ejemplo en tu .env/compose)."
    )

def log_verbose(message: str, level: str = "INFO") -> str:
    """
    Logging personalizado: imprime en consola, envía al logger y (opcional) guarda en DB logs.
    """
    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    full_msg = f"[{timestamp}] [{level}] {message}"
    print(full_msg)
    level_int = _LEVELS.get(str(level).upper(), logging.INFO)
    logger.log(level_int, full_msg)
    
    # Opcional: Guarda en tabla logs de la DB si existe
    try:
        with sqlite3.connect(DATABASE_PATH) as conn:
            cursor = conn.cursor()
            cursor.execute("INSERT INTO logs (level, message, timestamp) VALUES (?, ?, ?)", (level, message, timestamp))
            conn.commit()
    except Exception as e:
        print(f"Error guardando log en DB: {e}")  # Ignora si DB no está lista
    
    return full_msg

def get_cached_data(key: str, max_age: int = 86400) -> Optional[Any]:
    """
    Obtiene datos del caché SQLite si no han expirado.
    """
    try:
        with sqlite3.connect(DATABASE_PATH) as conn:
            cursor = conn.cursor()
            cursor.execute('SELECT data, timestamp FROM cache WHERE key = ?', (key,))
            result = cursor.fetchone()
            if result and (time.time() - result[1]) < max_age:
                return json.loads(result[0])
    except Exception as e:
        log_verbose(f"Error leyendo caché para {key}: {e}", "ERROR")
    return None

def set_cached_data(key: str, data: Any) -> None:
    """
    Guarda datos en el caché SQLite.
    """
    try:
        with sqlite3.connect(DATABASE_PATH) as conn:
            cursor = conn.cursor()
            serialized_data = json.dumps(data)
            cursor.execute('INSERT OR REPLACE INTO cache (key, data, timestamp) VALUES (?, ?, ?)',
                           (key, serialized_data, time.time()))
            conn.commit()
    except Exception as e:
        log_verbose(f"Error guardando caché para {key}: {e}", "ERROR")

# =============================================================================
# UTILIDADES COMPARTIDAS (extraídas de routers y services para dedup)
# =============================================================================

def _to_utc_datetime(value: object) -> Optional[datetime]:
    """Convert a value to a timezone-aware UTC datetime.

    Historical data in this project is persisted as naive UTC datetimes.
    If *value* is naive, it is assumed to be UTC.
    """
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, str):
        raw = value.strip()
        if not raw:
            return None
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(raw)
        except ValueError:
            return None
    else:
        return None

    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def resolve_operating_day(
    operating_date: Optional[date],
    *,
    now_utc: Optional[datetime] = None,
) -> date:
    """Resolve the operating day, defaulting to current UTC date.

    Raises HTTPException 422 if *operating_date* does not match today (UTC).
    """
    from backend.services import recommendation_guardrails_metrics

    if now_utc is None:
        now_utc = datetime.now(timezone.utc)
    today_utc = now_utc.date()
    if operating_date is None:
        return today_utc
    if operating_date != today_utc:
        recommendation_guardrails_metrics.increment(
            "router_reject_fecha_operativa_distinta_hoy"
        )
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "fecha_operativa debe coincidir con la fecha UTC actual "
                f"({today_utc.isoformat()})."
            ),
        )
    return today_utc


def is_missing_fixtures_results_error(exc: Exception) -> bool:
    """Check if an exception is a 'no such table: fixtures_results' error."""
    message = str(exc).lower()
    return "no such table" in message and "fixtures_results" in message


# legacy — no active callers
def save_bet(match_id: str, equipo1: str, equipo2: str, market: str, odds: float, probability: float,
             bet_size: float, result: str, reason: str, precision: float) -> None:
    with sqlite3.connect(DATABASE_PATH) as conn:
        cursor = conn.cursor()
        roi = ((odds * bet_size) - bet_size) / bet_size if result == 'win' else -1.0
        cursor.execute('''INSERT INTO bets (match_id, equipo1, equipo2, fecha, market, odds, probability, bet_size, result, reason, precision, roi)
                         VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                      (match_id, equipo1, equipo2, datetime.now(timezone.utc).strftime('%Y-%m-%d'), market, odds, probability,
                       bet_size, result, reason, precision, roi))
        conn.commit()

def get_bet_history() -> pd.DataFrame:
    with sqlite3.connect(DATABASE_PATH) as conn:
        return pd.read_sql_query("SELECT * FROM bets", conn)

# =============================================================================
# AUTENTICACIÓN JWT (añadido para /usuarios/me y login)
# =============================================================================
# Clave secreta y algoritmo usados para crear y validar tokens

def crear_token_jwt(data: dict, expires_delta: timedelta = timedelta(hours=1)):
    """
    Genera un token JWT a partir de un diccionario de datos (usualmente con 'sub': email).
    """
    secret_key = _require_secret_key()
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + expires_delta
    to_encode.update({"exp": expire})
    token = jwt.encode(to_encode, secret_key, algorithm=ALGORITHM)
    return token


def verificar_token_jwt(token: str):
    """
    Decodifica y valida un token JWT.
    Devuelve el payload (datos internos) si es válido.
    Lanza HTTP 401 si el token está expirado o es inválido.
    """
    secret_key = _require_secret_key()
    try:
        payload = jwt.decode(token, secret_key, algorithms=[ALGORITHM])
        if "sub" not in payload:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Token inválido: falta 'sub'",
            )
        return payload
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="El token ha expirado",
        )
    except jwt.InvalidTokenError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token inválido o corrupto",
        )
