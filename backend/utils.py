import sqlite3
import logging
from datetime import datetime
import json
import time
from typing import Any, Optional
import pandas as pd
# Configuración básica de logging (archivo fijini.log)
logging.basicConfig(filename='fijini.log', level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

def log_verbose(message: str, level: str = "INFO") -> str:
    """
    Logging personalizado: imprime en consola, guarda en archivo y (opcional) en DB logs.
    """
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    full_msg = f"[{timestamp}] [{level}] {message}"
    print(full_msg)
    logging.info(full_msg)  # Guarda en fijini.log
    
    # Opcional: Guarda en tabla logs de la DB si existe
    try:
        with sqlite3.connect('../database/fijini.db') as conn:  # Ajusta ruta relativa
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
        with sqlite3.connect('../database/fijini.db') as conn:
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
        with sqlite3.connect('../database/fijini.db') as conn:
            cursor = conn.cursor()
            serialized_data = json.dumps(data)
            cursor.execute('INSERT OR REPLACE INTO cache (key, data, timestamp) VALUES (?, ?, ?)',
                           (key, serialized_data, time.time()))
            conn.commit()
    except Exception as e:
        log_verbose(f"Error guardando caché para {key}: {e}", "ERROR")

# Helpers DB adicionales (save_bet, get_bet_history - mueve aquí si se usan en múltiples lugares)
def save_bet(match_id: str, equipo1: str, equipo2: str, market: str, odds: float, probability: float,
             bet_size: float, result: str, reason: str, precision: float) -> None:
    with sqlite3.connect('../database/fijini.db') as conn:
        cursor = conn.cursor()
        roi = ((odds * bet_size) - bet_size) / bet_size if result == 'win' else -1.0
        cursor.execute('''INSERT INTO bets (match_id, equipo1, equipo2, fecha, market, odds, probability, bet_size, result, reason, precision, roi)
                         VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                      (match_id, equipo1, equipo2, datetime.now().strftime('%Y-%m-%d'), market, odds, probability,
                       bet_size, result, reason, precision, roi))
        conn.commit()

def get_bet_history() -> pd.DataFrame:
    with sqlite3.connect('../database/fijini.db') as conn:
        return pd.read_sql_query("SELECT * FROM bets", conn)