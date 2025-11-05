# backend/database.py
from sqlalchemy import create_engine
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker
import sqlite3
import os
from sqlalchemy import Column, Integer, String, Float, DateTime, JSON
from datetime import datetime

# === RUTA ABSOLUTA SEGURA (válida sin importar desde dónde se ejecute) ===
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_FOLDER = os.path.join(BASE_DIR, "database")
os.makedirs(DB_FOLDER, exist_ok=True)  # crea la carpeta si falta
DATABASE_PATH = os.path.join(DB_FOLDER, "fijini.db")
DATABASE_URL = f"sqlite:///{DATABASE_PATH}"

# === CONFIGURACIÓN DE SQLALCHEMY ===
engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def init_db():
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
        conn.commit()


def get_db():
    """Provee una sesión de base de datos para FastAPI dependency injection"""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


class Analisis(Base):
    __tablename__ = "analisis"

    id = Column(Integer, primary_key=True, index=True)
    equipo_local = Column(String, nullable=False)
    equipo_visitante = Column(String, nullable=False)
    prob_local = Column(Float)
    prob_empate = Column(Float)
    prob_visitante = Column(Float)
    confianza = Column(Float)
    recomendacion = Column(String)
    stats_local = Column(JSON)
    stats_visitante = Column(JSON)
    kelly = Column(JSON)
    fecha = Column(DateTime, default=datetime.utcnow)
