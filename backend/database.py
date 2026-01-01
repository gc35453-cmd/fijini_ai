# backend/database.py
from __future__ import annotations

import os
import sqlite3
from typing import Dict

from sqlalchemy import create_engine
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker

# === RUTA ABSOLUTA SEGURA (válida sin importar desde dónde se ejecute) ===
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Si DATABASE_URL viene por entorno (docker-compose/.env), lo respetamos.
# Nota: este proyecto usa sqlite3 directamente en init_db/cache/logs, por lo que debe ser SQLite.
ENV_DATABASE_URL = os.getenv("DATABASE_URL")

if ENV_DATABASE_URL:
    DATABASE_URL = ENV_DATABASE_URL

    if not DATABASE_URL.startswith("sqlite:///"):
        raise RuntimeError(
            "DATABASE_URL debe ser sqlite:///... porque el proyecto usa sqlite3 (DATABASE_PATH) para cache/logs."
        )

    raw_path = DATABASE_URL.replace("sqlite:///", "", 1)
    if not os.path.isabs(raw_path):
        raw_path = os.path.join(BASE_DIR, raw_path)

    DATABASE_PATH = os.path.abspath(raw_path)
    DB_FOLDER = os.path.dirname(DATABASE_PATH)
    os.makedirs(DB_FOLDER, exist_ok=True)
else:
    DB_FOLDER = os.path.join(BASE_DIR, "database")
    os.makedirs(DB_FOLDER, exist_ok=True)  # crea la carpeta si falta
    DATABASE_PATH = os.path.join(DB_FOLDER, "fijini.db")
    DATABASE_URL = f"sqlite:///{DATABASE_PATH}"

# === CONFIGURACIÓN DE SQLALCHEMY ===
engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

def _ensure_columns(cursor: sqlite3.Cursor, table: str, required: Dict[str, str]) -> None:
    cursor.execute(f"PRAGMA table_info({table})")
    existing = {row[1] for row in cursor.fetchall()}
    for column, ddl in required.items():
        if column not in existing:
            cursor.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")


def init_db() -> None:
    """Inicializa todas las tablas necesarias en fijini.db"""
    from backend import models  # importación diferida (evita bucles)

    Base.metadata.create_all(bind=engine)

    # Tablas adicionales directas (caché, logs, etc.)
    with sqlite3.connect(DATABASE_PATH) as conn:
        cursor = conn.cursor()
        cursor.execute(
            """CREATE TABLE IF NOT EXISTS cache (
                   key TEXT PRIMARY KEY,
                   data TEXT,
                   timestamp REAL
               )"""
        )
        cursor.execute(
            """CREATE TABLE IF NOT EXISTS logs (
                   id INTEGER PRIMARY KEY AUTOINCREMENT,
                   level TEXT,
                   message TEXT,
                   timestamp TEXT
               )"""
        )
        cursor.execute(
            """CREATE TABLE IF NOT EXISTS bets (
                   match_id TEXT,
                   equipo1 TEXT,
                   equipo2 TEXT,
                   fecha TEXT,
                   market TEXT,
                   odds REAL,
                   probability REAL,
                   bet_size REAL,
                   result TEXT,
                   reason TEXT,
                   precision REAL,
                   roi REAL
               )"""
        )
        cursor.execute(
            """CREATE TABLE IF NOT EXISTS simulations (
                   id INTEGER PRIMARY KEY AUTOINCREMENT,
                   match_id TEXT,
                   sim_goals1 INTEGER,
                   sim_goals2 INTEGER,
                   outcome TEXT,
                   iteration INTEGER
               )"""
        )

        _ensure_columns(
            cursor,
            "analisis",
            {
                "partido_id": "INTEGER",
                "probabilidad_local": "REAL",
                "probabilidad_empate": "REAL",
                "probabilidad_visitante": "REAL",
                "confianza": "REAL",
                "kelly_stake": "REAL",
                "recomendacion": "TEXT",
                "stats_local": "TEXT",
                "stats_visitante": "TEXT",
                "kelly_json": "TEXT",
                "fecha_analisis": "TEXT",
            },
        )

        conn.commit()


def get_db():
    """Provee una sesión de base de datos para FastAPI dependency injection"""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


