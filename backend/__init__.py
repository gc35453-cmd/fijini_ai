# backend/__init__.py
# Re-export utilidades principales y garantiza la carga de submódulos críticos.

from . import models  # noqa: F401  # Asegura disponibilidad de backend.models
from .ai_engine import (  # noqa: F401
    calcular_puntaje_selector,
    get_competitions,
    get_match_data,
    get_matches,
    get_odds,
    get_weather,
    preprocess_data,
    predict_bet,
    recommend_bet,
    run_monte_carlo_simulation,
)
from .utils import get_cached_data, log_verbose, set_cached_data  # noqa: F401
