# backend/__init__.py
"""Convenience exports for the backend package."""

from __future__ import annotations

try:  # pragma: no cover - depende de dependencias opcionales
    from .ai_engine import (  # type: ignore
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
except ModuleNotFoundError:  # Faltan dependencias opcionales (por ejemplo pandas)
    calcular_puntaje_selector = None
    get_competitions = None
    get_match_data = None
    get_matches = None
    get_odds = None
    get_weather = None
    preprocess_data = None
    predict_bet = None
    recommend_bet = None
    run_monte_carlo_simulation = None

try:
    from .utils import get_cached_data, log_verbose, set_cached_data
except ModuleNotFoundError:
    def log_verbose(message: str, level: str = "INFO") -> str:  # pragma: no cover
        print(f"[{level}] {message}")
        return message


    def get_cached_data(*_, **__):  # pragma: no cover
        return None


    def set_cached_data(*_, **__):  # pragma: no cover
        return None