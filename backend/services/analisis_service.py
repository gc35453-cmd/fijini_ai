# backend/services/analisis_service.py
import json
from datetime import datetime
from sqlalchemy.orm import Session
from backend.models import Apuesta  # si luego hacemos vinculación
import sqlite3
import os

from backend.database import DATABASE_PATH

def guardar_analisis_en_db(equipo_local: str, equipo_visitante: str, resultado: dict):
    """
    Guarda el resultado del análisis IA en la tabla 'analisis'.
    Si la tabla no existe, se crea automáticamente.
    """
    try:
        if not os.path.exists(DATABASE_PATH):
            raise FileNotFoundError(f"No se encontró la base de datos en {DATABASE_PATH}")

        with sqlite3.connect(DATABASE_PATH) as conn:
            cursor = conn.cursor()

            # Crear tabla si no existe
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS analisis (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    equipo_local TEXT,
                    equipo_visitante TEXT,
                    prediccion TEXT,
                    confianza REAL,
                    stats_local TEXT,
                    stats_visitante TEXT,
                    kelly TEXT,
                    timestamp TEXT
                )
            """)

            # Insertar análisis
            cursor.execute("""
                INSERT INTO analisis (equipo_local, equipo_visitante, prediccion, confianza, 
                                      stats_local, stats_visitante, kelly, timestamp)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                equipo_local,
                equipo_visitante,
                json.dumps(resultado.get("prediccion", {})),
                resultado.get("confianza", 0),
                json.dumps(resultado.get("stats_local", {})),
                json.dumps(resultado.get("stats_visitante", {})),
                json.dumps(resultado.get("kelly", {})),
                datetime.now().isoformat()
            ))

            conn.commit()

            print(f"💾 Análisis de {equipo_local} vs {equipo_visitante} guardado correctamente.")

    except Exception as e:
        print(f"❌ Error al guardar el análisis en la base de datos: {e}")
