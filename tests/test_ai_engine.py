import sys
import os
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import pandas as pd
from backend.ai_engine import (
    get_competitions,
    get_matches,
    get_match_data,
    get_odds,
    get_weather,
    preprocess_data,
    predict_bet,
    run_monte_carlo_simulation,
    recommend_bet,
    calcular_puntaje_selector
)
from backend.utils import log_verbose

# Configurar entorno
os.environ["API_FOOTBALL_KEY"] = ""  # Dejar vacío para datos simulados
os.environ["OPENWEATHERMAP_API_KEY"] = ""
os.environ["THE_ODDS_API_KEY"] = ""

def test_ai_engine():
    print("=== Prueba de ai_engine.py ===")
    
    # 1. Probar get_competitions
    competitions = get_competitions()
    print("Competitions:", competitions)
    assert isinstance(competitions, list), "get_competitions debe devolver una lista"
    assert len(competitions) > 0, "get_competitions no devolvió datos"
    
    # 2. Probar get_matches
    league_id = "128"  # Liga Profesional
    date = "2025-10-14"
    matches = get_matches(league_id, date)
    print("Matches:", matches)
    assert isinstance(matches, list), "get_matches debe devolver una lista"
    assert len(matches) > 0, "get_matches no devolvió datos"
    
    # 3. Probar get_match_data
    match_id = "1"
    team_id_home = "1"
    team_id_away = "2"
    match_data_home = get_match_data(match_id, team_id_home)
    match_data_away = get_match_data(match_id, team_id_away)
    print("Match Data Home:", match_data_home)
    print("Match Data Away:", match_data_away)
    assert isinstance(match_data_home, dict), "get_match_data (home) debe devolver un diccionario"
    assert isinstance(match_data_away, dict), "get_match_data (away) debe devolver un diccionario"
    assert "goles_avg" in match_data_home, "get_match_data no devolvió estadísticas esperadas"
    
    # 4. Probar get_odds
    odds = get_odds(match_id)
    print("Odds:", odds)
    assert isinstance(odds, dict), "get_odds debe devolver un diccionario"
    assert "home_win" in odds, "get_odds no devolvió cuotas esperadas"
    
    # 5. Probar get_weather
    city = "Rosario"
    weather = get_weather(city)
    print("Weather:", weather)
    assert isinstance(weather, dict), "get_weather debe devolver un diccionario"
    assert "weather" in weather, "get_weather no devolvió datos climáticos esperados"
    
    # 6. Probar preprocess_data
    df, pentagon_data = preprocess_data(match_data_home, match_data_away, odds, weather)
    print("Pentagon Data:", pentagon_data)
    assert isinstance(df, pd.DataFrame), "preprocess_data debe devolver un DataFrame"
    assert isinstance(pentagon_data, dict), "preprocess_data debe devolver pentagon_data como diccionario"
    
    # 7. Probar predict_bet
    prob_bet = predict_bet(df, live=False, event_type="1X2", umbral=0.6)
    print("Predict Bet:", prob_bet)
    assert isinstance(prob_bet, dict), "predict_bet debe devolver un diccionario"
    assert "probability" in prob_bet, "predict_bet no devolvió probabilidad"
    
    # 8. Probar run_monte_carlo_simulation
    monte_carlo = run_monte_carlo_simulation(match_data_home, match_data_away, {"id": match_id})
    print("Monte Carlo:", monte_carlo)
    assert isinstance(monte_carlo, dict), "run_monte_carlo_simulation debe devolver un diccionario"
    assert "win_prob1" in monte_carlo, "run_monte_carlo_simulation no devolvió probabilidades"
    
    # 9. Probar calcular_puntaje_selector
    puntaje_home, puntaje_away = calcular_puntaje_selector(match_data_home, match_data_away)
    print("Puntaje Selector (Home, Away):", puntaje_home, puntaje_away)
    assert isinstance(puntaje_home, float), "calcular_puntaje_selector debe devolver float para home"
    assert isinstance(puntaje_away, float), "calcular_puntaje_selector debe devolver float para away"
    
    # 10. Probar recommend_bet
    recomendacion = recommend_bet(prob_bet["probability"], monte_carlo["win_prob1"], odds, bankroll=100, weather_factor=1.0)
    print("Recomendación:", recomendacion)
    assert isinstance(recomendacion, dict), "recommend_bet debe devolver un diccionario"
    assert "recommendation" in recomendacion, "recommend_bet no devolvió recomendación"
    
    print("=== Todas las pruebas pasaron ===")

if __name__ == "__main__":
    test_ai_engine()