import json
import os
from typing import Iterable, List, Optional

DEFAULT_ALLOWED_ORIGINS = ["http://localhost:5173"]


def validate_runtime_config() -> None:
    secret_key = os.getenv("SECRET_KEY")
    if not secret_key or not secret_key.strip():
        raise RuntimeError(
            "SECRET_KEY no está configurada. Definila como variable de entorno (por ejemplo en tu .env/compose)."
        )
    if secret_key.strip().lower() in {"change_me", "changeme", "secret", "test"}:
        raise RuntimeError(
            "SECRET_KEY usa un valor por defecto inseguro "
            "('change_me', 'changeme', 'secret', 'test'). Configurá una clave fuerte."
        )


def parse_allowed_origins(raw: Optional[str]) -> List[str]:
    if raw is None:
        return list(DEFAULT_ALLOWED_ORIGINS)

    text = raw.strip()
    if not text:
        return list(DEFAULT_ALLOWED_ORIGINS)

    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        parsed = None

    if isinstance(parsed, list):
        return _normalize_list(parsed)
    if isinstance(parsed, str):
        normalized = _normalize_list([parsed])
        if normalized:
            return normalized

    if text.startswith("[") and text.endswith("]"):
        inner = text[1:-1].strip()
        if not inner:
            return []
        normalized = _split_and_clean(inner)
        if normalized:
            return normalized
        return []

    normalized = _split_and_clean(text)
    if normalized:
        return normalized

    return list(DEFAULT_ALLOWED_ORIGINS)


def is_scheduler_enabled() -> bool:
    raw = os.getenv("SCHEDULER_ENABLED")
    if raw is not None:
        return str(raw).strip().lower() == "true"
    return os.getenv("ML_SCHEDULER_ENABLED", "false").strip().lower() == "true"


def allow_simulated_recommendations() -> bool:
    raw = os.getenv("ALLOW_SIMULATED_RECOMMENDATIONS", "false")
    return str(raw).strip().lower() == "true"


def _normalize_list(values: Iterable[object]) -> List[str]:
    cleaned = []
    for item in values:
        if item is None:
            continue
        value = str(item).strip()
        if not value:
            continue
        cleaned_value = _strip_quotes(value)
        if cleaned_value:
            cleaned.append(cleaned_value)
    return cleaned


def _split_and_clean(value: str) -> List[str]:
    parts = [part.strip() for part in value.split(",")]
    cleaned = []
    for part in parts:
        if not part:
            continue
        cleaned_value = _strip_quotes(part)
        if cleaned_value:
            cleaned.append(cleaned_value)
    return cleaned


def _strip_quotes(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        return value[1:-1].strip()
    return value.strip()

# --- DATA SOURCE MODE ---
DATA_SOURCE_MODE = os.getenv("DATA_SOURCE_MODE", "api_football").strip().lower()
if DATA_SOURCE_MODE not in ("api_football", "free_tier"):
    import logging
    logging.getLogger(__name__).warning("Invalid DATA_SOURCE_MODE '%s', falling back to 'api_football'", DATA_SOURCE_MODE)
    DATA_SOURCE_MODE = "api_football"


# --- PIPELINE LEAGUE IDS ---
def get_pipeline_league_ids() -> List[int]:
    """Parse PIPELINE_LEAGUE_IDS env var (comma-separated). Default: [78]."""
    raw = os.getenv("PIPELINE_LEAGUE_IDS", "78").strip()
    if not raw:
        return [78]
    try:
        return [int(x.strip()) for x in raw.split(",") if x.strip()]
    except ValueError:
        return [78]
