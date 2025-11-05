# backend/__init__.py
# Puede estar vacío o incluir importaciones para facilitar el uso del módulo
from .ai_engine import get_competitions, get_matches, get_match_data, get_odds, get_weather, preprocess_data, predict_bet, run_monte_carlo_simulation, recommend_bet, calcular_puntaje_selector
from .utils import log_verbose, get_cached_data, set_cached_data