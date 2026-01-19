import pandas as pd
import requests
import numpy as np
from scipy.stats import poisson
import xgboost as xgb
from sklearn.calibration import CalibratedClassifierCV
from datetime import datetime
from typing import Dict, Optional, Tuple, List, Any
from dotenv import load_dotenv
import os
import time
import json
import logging
import sqlite3  # Para guardar simulaciones en DB
from functools import lru_cache

from backend.database import DATABASE_PATH
from backend.utils import log_verbose, get_cached_data, set_cached_data  # Ajusta si está en utils.py
from backend.services.model_service import predict_proba_from_dict
load_dotenv()
API_FOOTBALL_KEY = os.getenv("API_FOOTBALL_KEY")
OPENWEATHERMAP_API_KEY = os.getenv("OPENWEATHERMAP_API_KEY")
THE_ODDS_API_KEY = os.getenv("THE_ODDS_API_KEY")
RETRIES_API = 3  # De G

# Constantes (fallback simulados de Streamlit)
SIMULATED_COMPETITIONS = [  
    {'country': {'name': 'Argentina'}, 'league': {'id': 128, 'name': 'Liga Profesional'}},
    {'country': {'name': 'Argentina'}, 'league': {'id': 129, 'name': 'Copa Argentina'}}
]
SIMULATED_MATCHES = [  
    {'fixture': {'id': '1', 'status': {'short': 'NS'}, 'venue': {'city': 'Rosario'}}, 'teams': {'home': {'id': 1, 'name': 'Rosario Central'}, 'away': {'id': 2, 'name': 'Huracán'}}, 'goals': {'home': None, 'away': None}}
]
SIMULATED_MATCH_DATA = {  
    '1_1': {'goles_avg': 1.5, 'xg': 1.4, 'goals_against_avg': 1.2, 'possession': 55, 'points_last_5': 7, 'shots_on_target': 4, 'corners': 5, 'fouls': 10, 'yellow_cards': 2, 'injuries': 'N/A', 'key_player': {'duels_won': 6}},
    '1_2': {'goles_avg': 1.2, 'xg': 1.1, 'goals_against_avg': 1.4, 'possession': 45, 'points_last_5': 5, 'shots_on_target': 3, 'corners': 4, 'fouls': 12, 'yellow_cards': 3, 'injuries': 'N/A', 'key_player': {'duels_won': 5}}
}
DEFAULT_THRESHOLDS = {  
    'goles': {'primer_tiempo': 1.0, 'segundo_tiempo': 1.5},
    'córners': {'primer_tiempo': 3.0, 'segundo_tiempo': 5.0},
    'tarjetas': {'primer_tiempo': 1.0, 'segundo_tiempo': 2.0},
    'faltas': {'primer_tiempo': 5.0, 'segundo_tiempo': 8.0},
    'saques_de_banda': {'primer_tiempo': 10.0, 'segundo_tiempo': 15.0},
    'saques_de_meta': {'primer_tiempo': 4.5, 'segundo_tiempo': 6.5},
    'tiros_al_área': {'primer_tiempo': 2.0, 'segundo_tiempo': 3.0},
    'posesión': {'primer_tiempo': 50.0, 'segundo_tiempo': 50.0}
}
SELECTOR_WEIGHTS = {  
    'goles_anotados': 0.20,
    'goles_recibidos': 0.15,
    'posesión': 0.25,
    'tiros_totales': 0.15,
    'córners': 0.15,
    'paradas': 0.05,
    'faltas': 0.03,
    'tarjetas_amarillas': 0.02
}
RADAR_METRICS = ["avg_goals_scored", "avg_goals_conceded", "avg_possession", "win_rate", "avg_shots", "form_factor"]
SIMULATIONS_N = 5000

# Scraper Reintegrado (funciones de Streamlit adaptadas)
@lru_cache(maxsize=100)
def get_competitions() -> List[Dict]:
    cache_key = 'competitions'
    cached = get_cached_data(cache_key)
    if cached:
        return cached
    for attempt in range(RETRIES_API):
        try:
            if API_FOOTBALL_KEY:
                url = "https://v3.football.api-sports.io/leagues"
                headers = {'x-apisports-key': API_FOOTBALL_KEY}
                response = requests.get(url, headers=headers, timeout=10)
                response.raise_for_status()
                data = response.json()['response']
                set_cached_data(cache_key, data)
                return data
            else:
                log_verbose("Usando datos simulados para competiciones (sin clave).", "WARNING")
                return SIMULATED_COMPETITIONS
        except requests.RequestException as e:
            log_verbose(f"Error al obtener competiciones (intento {attempt+1}): {e}", "WARNING")
            time.sleep(2 ** attempt)
    return SIMULATED_COMPETITIONS

@lru_cache(maxsize=100)
def get_matches(league_id: str, date: str) -> List[Dict]:
    cache_key = f'matches_{league_id}_{date}'
    cached = get_cached_data(cache_key, 3600)
    if cached:
        return cached
    for attempt in range(RETRIES_API):
        try:
            if API_FOOTBALL_KEY:
                url = f"https://v3.football.api-sports.io/fixtures?league={league_id}&date={date}"
                headers = {'x-apisports-key': API_FOOTBALL_KEY}
                response = requests.get(url, headers=headers, timeout=10)
                response.raise_for_status()
                data = response.json()['response']
                set_cached_data(cache_key, data)
                return data
            else:
                return SIMULATED_MATCHES
        except Exception as e:
            log_verbose(f"Error en get_matches (intento {attempt+1}): {e}", "WARNING")
            time.sleep(2 ** attempt)
    return SIMULATED_MATCHES

@lru_cache(maxsize=100)
def get_match_data(match_id: str, team_id: str) -> Dict:
    cache_key = f'match_data_{match_id}_{team_id}'
    cached = get_cached_data(cache_key, 3600)
    if cached:
        return cached
    for attempt in range(RETRIES_API):
        try:
            if API_FOOTBALL_KEY:
                url = f"https://v3.football.api-sports.io/teams/statistics?league=128&season=2025&team={team_id}"
                headers = {'x-apisports-key': API_FOOTBALL_KEY}
                response = requests.get(url, headers=headers, timeout=10)
                response.raise_for_status()
                data = response.json()['response']
                stats = {
                    'goles_avg': float(data.get('goals', {}).get('for', {}).get('average', {}).get('total', 0)),
                    'xg': float(data.get('xg', 0)),
                    'goals_against_avg': float(data.get('goals', {}).get('against', {}).get('average', {}).get('total', 0)),
                    'possession': float(data.get('possession', 50)),
                    'points_last_5': int(data.get('last_5', {}).get('points', 0)),
                    'shots_on_target': int(data.get('shots', {}).get('on', 0)),
                    'corners': int(data.get('corners', {}).get('total', 0)),
                    'fouls': int(data.get('fouls', {}).get('committed', 0)),
                    'yellow_cards': int(data.get('cards', {}).get('yellow', 0)),
                    'injuries': data.get('injuries', 'N/A'),
                    'key_player': {'duels_won': int(data.get('players', {}).get('key', {}).get('duels', {}).get('won', 0))}
                }
                if stats['possession'] > 100 or stats['possession'] < 0:
                    stats['possession'] = 50.0
                set_cached_data(cache_key, stats)
                return stats
            else:
                return SIMULATED_MATCH_DATA.get(f"{match_id}_{team_id}", {})
        except Exception as e:
            log_verbose(f"Error en get_match_data (intento {attempt+1}): {e}", "WARNING")
            time.sleep(2 ** attempt)
    return SIMULATED_MATCH_DATA.get(f"{match_id}_{team_id}", {})

@lru_cache(maxsize=100)
def get_odds(match_id: str) -> Dict:
    cache_key = f'odds_{match_id}'
    cached = get_cached_data(cache_key, 3600)
    if cached:
        return cached
    for attempt in range(RETRIES_API):
        try:
            if THE_ODDS_API_KEY:
                url = f"https://api.the-odds-api.com/v4/sports/soccer/odds/?apiKey={THE_ODDS_API_KEY}&regions=eu&oddsFormat=decimal&markets=h2h"
                response = requests.get(url, timeout=10)
                response.raise_for_status()
                data = response.json()
                # Filtrar por match_id y extraer odds (adaptar según respuesta real)
                odds = {'home_win': 2.0, 'draw': 3.0, 'away_win': 3.0}  # Placeholder real
                set_cached_data(cache_key, odds)
                return odds
            else:
                return {'home_win': 2.1, 'draw': 3.2, 'away_win': 2.3}
        except Exception as e:
            log_verbose(f"Error en get_odds (intento {attempt+1}): {e}", "WARNING")
            time.sleep(2 ** attempt)
    return {'home_win': 2.1, 'draw': 3.2, 'away_win': 2.3}

@lru_cache(maxsize=100)
def get_weather(city: str) -> Dict:
    cache_key = f'weather_{city}'
    cached = get_cached_data(cache_key, 3600)
    if cached:
        return cached
    for attempt in range(RETRIES_API):
        try:
            if OPENWEATHERMAP_API_KEY:
                url = f"http://api.openweathermap.org/data/2.5/weather?q={city}&appid={OPENWEATHERMAP_API_KEY}&units=metric"
                response = requests.get(url, timeout=10)
                response.raise_for_status()
                data = response.json()
                weather = {
                    'weather': [{'description': data.get('weather', [{}])[0].get('description', 'Clear')}],
                    'rain': 1 if 'rain' in data.get('weather', [{}])[0].get('main', '').lower() else 0,
                    'wind': {'speed': data.get('wind', {}).get('speed', 0)},
                    'main': {'temp': data.get('main', {}).get('temp', 15), 'humidity': data.get('main', {}).get('humidity', 60)}
                }
                set_cached_data(cache_key, weather)
                return weather
            else:
                return {'weather': [{'description': 'Clear'}], 'rain': 0, 'wind': {'speed': 0}, 'main': {'temp': 15, 'humidity': 60}}
        except Exception as e:
            log_verbose(f"Error en get_weather (intento {attempt+1}): {e}", "WARNING")
            time.sleep(2 ** attempt)
    return {'weather': [{'description': 'Clear'}], 'rain': 0, 'wind': {'speed': 0}, 'main': {'temp': 15, 'humidity': 60}}

# Resto del motor IA (preprocess, predict, etc. - copia completa de Streamlit)
def preprocess_data(match_data_home: Dict, match_data_away: Dict, odds_data: Dict, weather_data: Dict) -> Tuple[pd.DataFrame, Dict]:
    df_home = pd.DataFrame([match_data_home]) if match_data_home else pd.DataFrame()
    df_away = pd.DataFrame([match_data_away]) if match_data_away else pd.DataFrame()
    df = pd.concat([df_home, df_away], ignore_index=True)
    
    # Normalización de posesión
    if 'possession' in df.columns:
        df['possession'] = df['possession'].clip(0, 100)
        if df['possession'].sum() != 100:
            df['possession'] = df['possession'] / df['possession'].sum() * 100
            log_verbose("Posesión normalizada para sumar 100%", "INFO")
    
    # Factores climáticos
    weather_factor = 1.0
    if weather_data.get('rain', 0) > 0.5:
        weather_factor *= 0.9
    if weather_data.get('wind', {}).get('speed', 0) > 10:
        weather_factor *= 0.95
    
    # Datos para radar
    pentagon_data = {
        'home': {
            'avg_goals_scored': match_data_home.get('goles_avg', 0),
            'avg_goals_conceded': match_data_home.get('goals_against_avg', 0),
            'avg_possession': match_data_home.get('possession', 50),
            'win_rate': match_data_home.get('points_last_5', 0) / 15,
            'avg_shots': match_data_home.get('shots_on_target', 0),
            'form_factor': match_data_home.get('points_last_5', 0) / 15
        },
        'away': {
            'avg_goals_scored': match_data_away.get('goles_avg', 0),
            'avg_goals_conceded': match_data_away.get('goals_against_avg', 0),
            'avg_possession': match_data_away.get('possession', 50),
            'win_rate': match_data_away.get('points_last_5', 0) / 15,
            'avg_shots': match_data_away.get('shots_on_target', 0),
            'form_factor': match_data_away.get('points_last_5', 0) / 15
        }
    }
    
    return df, pentagon_data

def predict_bet(df: pd.DataFrame, live: bool, event_type: str, umbral: float) -> Dict:
    if df.empty:
        log_verbose("DataFrame vacío en predict_bet", "ERROR")
        return {'probability': 0.0, 'recommendation': 'No apostar'}
    
    features = ['goles_avg', 'xg', 'goals_against_avg', 'possession', 'shots_on_target', 'corners']
    X = df[features].fillna(0)
    
    model = xgb.XGBClassifier(random_state=42)
    model = CalibratedClassifierCV(model, cv=5, method='sigmoid')
    model.fit(X, np.zeros(len(X)))  # Placeholder: requiere datos reales
    probs = model.predict_proba(X)[:, 1]
    
    prob = probs.mean() if len(probs) > 0 else 0.0
    prob_adjusted = prob * (0.95 if live else 1.0)
    
    return {
        'probability': prob_adjusted,
        'recommendation': 'Apostar' if prob_adjusted > umbral else 'No apostar'
    }

def run_monte_carlo_simulation(team1_stats: Dict, team2_stats: Dict, api_data: Optional[Dict], n_sims: int = SIMULATIONS_N) -> Dict:
    pred_goals1 = np.random.poisson(team1_stats.get('goles_avg', 1.5), n_sims)
    pred_goals2 = np.random.poisson(team2_stats.get('goles_avg', 1.2), n_sims)
    win_prob1 = np.mean(pred_goals1 > pred_goals2)
    draw_prob = np.mean(pred_goals1 == pred_goals2)
    win_prob2 = np.mean(pred_goals1 < pred_goals2)

    with sqlite3.connect(DATABASE_PATH) as conn:
        cursor = conn.cursor()
        for i in range(n_sims):
            cursor.execute('INSERT INTO simulations (match_id, sim_goals1, sim_goals2, outcome, iteration) VALUES (?, ?, ?, ?, ?)',
                          (api_data.get('id', '1') if api_data else '1', int(pred_goals1[i]), int(pred_goals2[i]),
                           'win1' if pred_goals1[i] > pred_goals2[i] else 'draw' if pred_goals1[i] == pred_goals2[i] else 'win2', i))
        conn.commit()
    
    return {
        'pred_goals1': pred_goals1.mean(),
        'pred_goals2': pred_goals2.mean(),
        'win_prob1': win_prob1,
        'draw_prob': draw_prob,
        'win_prob2': win_prob2,
        'confidence': np.std([win_prob1, draw_prob, win_prob2])
    }

def calculate_kelly_detailed(prob: float, odds: float, bankroll: float) -> Dict:
    ev = (prob * (odds - 1)) - (1 - prob)
    amount = bankroll * (ev / (odds - 1)) if ev > 0 else 0
    return {
        'amount': round(amount, 2),
        'ev': round(ev, 3),
        'recommendation': 'Apostar' if amount > 0 else 'No apostar'
    }

def calcular_puntaje_selector(match_data_home: Dict, match_data_away: Dict) -> Tuple[float, float]:
    puntaje_home = sum(match_data_home.get(k, 0) * v for k, v in SELECTOR_WEIGHTS.items())
    puntaje_away = sum(match_data_away.get(k, 0) * v for k, v in SELECTOR_WEIGHTS.items())
    return puntaje_home, puntaje_away

def recommend_bet(prob_xgb: float, prob_monte: float, odds: Dict, bankroll: float, weather_factor: float, is_classic: bool = False) -> Dict:
    prob = (prob_xgb + prob_monte) / 2
    prob_adjusted = prob * (0.9 if is_classic else 1.0) * weather_factor
    kelly = calculate_kelly_detailed(prob_adjusted, odds.get('home_win', 2.1), bankroll)

    return {
        'probability': prob_adjusted,
        'bet_size': kelly['amount'],
        'recommendation': kelly['recommendation'],
        'ev': kelly['ev'],
        'market': '1X2'
    }

def _normalizar_kelly_api(kelly: Any, recomendacion_default: Optional[str] = None) -> Dict[str, Any]:
    """
    Normaliza la estructura de kelly para que siempre sea compatible con KellyInfo:
    {apuesta_sugerida, amount, ev, recomendacion}.
    También mapea claves comunes en inglés si aparecen.
    """
    if not isinstance(kelly, dict):
        kelly = {}

    k = dict(kelly)

    # Mapear posibles claves en inglés (por compatibilidad futura)
    if "recommendation" in k and "recomendacion" not in k:
        k["recomendacion"] = k.pop("recommendation")
    if "bet_size" in k and "amount" not in k:
        k["amount"] = k["bet_size"]

    apuesta = k.get("apuesta_sugerida")
    amount = k.get("amount")

    # Sincronizar apuesta_sugerida <-> amount si falta una
    if apuesta is None and amount is not None:
        apuesta = amount
    if amount is None and apuesta is not None:
        amount = apuesta

    out = {
        "apuesta_sugerida": float(apuesta) if apuesta is not None else None,
        "amount": float(amount) if amount is not None else None,
        "ev": k.get("ev", None),
        "recomendacion": k.get("recomendacion", recomendacion_default),
    }
    if out["recomendacion"] is None and recomendacion_default is not None:
        out["recomendacion"] = recomendacion_default

    return out

# === FUNCIÓN PRINCIPAL PARA USO DESDE LA API ===
def analizar_partido(equipo_local: str, equipo_visitante: str, live: bool = False) -> dict:
    """
    Simula o ejecuta un análisis IA entre dos equipos.
    Devuelve datos compatibles con el esquema PartidoAnalisisResponse.
    """
    try:
        # 🧠 Datos simulados (más adelante usarán API real)
        resultado = {
            "prediccion": {
                "win_prob_local": 0.61,
                "draw_prob": 0.22,
                "win_prob_visitante": 0.17,
                "recomendacion": f"Gana {equipo_local}"
            },
            "confianza": 0.84,
            "stats_local": {
                "goles_promedio": 1.8,
                "goles_contra_promedio": 1.1,
                "posesion": 57,
                "win_rate": 0.68,
                "tiros_promedio": 10.4,
                "form_factor": 0.83
            },
            "stats_visitante": {
                "goles_promedio": 1.2,
                "goles_contra_promedio": 1.5,
                "posesion": 43,
                "win_rate": 0.45,
                "tiros_promedio": 8.1,
                "form_factor": 0.64
            },
            "kelly": _normalizar_kelly_api(
                {
                    "apuesta_sugerida": 50.0,
                    "amount": 50.0,
                    "ev": 0.15,
                    "recomendacion": "Apostar",
                }
            ),

            "timestamp": datetime.utcnow().isoformat()
        }

        return resultado

    except Exception as e:
        log_verbose(f"Error en analizar_partido: {e}", "ERROR")
        return {"error": str(e)}
# === INTEGRACIÓN CON MODELO ML REAL (solo cuando esté listo) ===

ML_ENABLED = os.getenv("ML_ENABLED", "false").lower() == "true"

def analizar_partido_real(features_dict: dict, contexto: Optional[Dict[str, Any]] = None) -> dict:
    """
    Usa el modelo XGBoost entrenado si está habilitado.
    """
    contexto = contexto or {}
    equipo_local = contexto.get("equipo_local", features_dict.get("equipo_local", "Local"))
    equipo_visitante = contexto.get("equipo_visitante", features_dict.get("equipo_visitante", "Visitante"))

    resultado_base = analizar_partido(equipo_local=equipo_local, equipo_visitante=equipo_visitante)

    if contexto.get("stats_local"):
        resultado_base["stats_local"] = contexto["stats_local"]
    if contexto.get("stats_visitante"):
        resultado_base["stats_visitante"] = contexto["stats_visitante"]

    try:
        if ML_ENABLED:
            proba = predict_proba_from_dict(features_dict)
            resultado_base["prediccion"].update(
                {
                    "win_prob_local": proba["local"],
                    "draw_prob": proba["empate"],
                    "win_prob_visitante": proba["visitante"],
                    "recomendacion": _recomendar(proba),
                }
            )
            resultado_base["confianza"] = max(proba.values())
            kelly_raw = resultado_base.get("kelly")
            reco_ml = _recomendar(proba)

            if isinstance(kelly_raw, dict):
                kelly_raw = {**kelly_raw, "recomendacion": reco_ml}
            else:
                kelly_raw = {"recomendacion": reco_ml}
            resultado_base["kelly"] = _normalizar_kelly_api(kelly_raw)

    except FileNotFoundError as exc:
        log_verbose(f"Modelo ML no encontrado. Usando modo simulación. Detalle: {exc}", "WARNING")
    except Exception as exc:  # noqa: BLE001
        log_verbose(f"Fallo al ejecutar el modelo ML. Usando fallback simulado. Detalle: {exc}", "ERROR")

    timestamp = contexto.get("timestamp") or resultado_base.get("timestamp")
    if isinstance(timestamp, datetime):
        resultado_base["timestamp"] = timestamp.isoformat()
    elif not timestamp:
        resultado_base["timestamp"] = datetime.utcnow().isoformat()

    return resultado_base

def _recomendar(proba: dict) -> str:
    k = max(proba, key=proba.get)
    return {"local": "Victoria local", "empate": "Empate", "visitante": "Victoria visitante"}[k]
