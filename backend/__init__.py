# backend/__init__.py
"""
Inicializa el paquete backend sin ejecutar dependencias pesadas (como AI Engine).
Importaciones perezosas para evitar errores al iniciar Uvicorn.
"""

# Importa solo los módulos básicos necesarios
from . import models  # Asegura disponibilidad de modelos ORM
from .utils import get_cached_data, log_verbose, set_cached_data

# Carga diferida (lazy import) para AI Engine
def load_ai_engine():
    from .ai_engine import (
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
    return {
        "calcular_puntaje_selector": calcular_puntaje_selector,
        "get_competitions": get_competitions,
        "get_match_data": get_match_data,
        "get_matches": get_matches,
        "get_odds": get_odds,
        "get_weather": get_weather,
        "preprocess_data": preprocess_data,
        "predict_bet": predict_bet,
        "recommend_bet": recommend_bet,
        "run_monte_carlo_simulation": run_monte_carlo_simulation,
    }
