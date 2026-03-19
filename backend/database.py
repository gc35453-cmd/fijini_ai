# backend/database.py
#
# DB access architecture: this project uses TWO access patterns to the same
# SQLite file (DATABASE_PATH):
#
#   1. SQLAlchemy ORM (via SessionLocal / get_db) — for CRUD tables:
#      usuarios, partidos, apuestas, analisis_ia.
#
#   2. Raw sqlite3.connect() — for papertrade tables:
#      paper_bets, prematch_value_signals, odds_snapshots, fixtures_results,
#      pipeline_runs.  Raw SQL is used here for explicit savepoint control
#      and batch-insert performance that the ORM layer complicates.
#
# Both paths resolve to the same DATABASE_PATH.  Do not unify them without
# careful consideration of the savepoint and performance requirements.
from __future__ import annotations

import logging
import os
import sqlite3
from typing import Dict

log = logging.getLogger(__name__)

from sqlalchemy import create_engine, event
from sqlalchemy.orm import declarative_base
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
    DATABASE_PATH = os.path.join(DB_FOLDER, "avenor.db")
    DATABASE_URL = f"sqlite:///{DATABASE_PATH}"

# === CONFIGURACIÓN DE SQLALCHEMY ===
engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False, "timeout": 20},
)


@event.listens_for(engine, "connect")
def _set_sqlite_pragmas(dbapi_conn, connection_record):
    """Enable WAL journal mode and relaxed synchronous for concurrency.

    WAL allows concurrent readers + one writer without blocking.
    NORMAL synchronous is safe with WAL and reduces fsync overhead.
    """
    cursor = dbapi_conn.cursor()
    cursor.execute("PRAGMA journal_mode=WAL;")
    cursor.execute("PRAGMA synchronous=NORMAL;")
    cursor.close()


SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

def _ensure_columns(cursor: sqlite3.Cursor, table: str, required: Dict[str, str]) -> None:
    safe_table = table.replace('"', '""')
    cursor.execute(f'PRAGMA table_info("{safe_table}")')
    existing = {row[1] for row in cursor.fetchall()}
    for column, ddl in required.items():
        if column not in existing:
            safe_col = column.replace('"', '""')
            try:
                cursor.execute(f'ALTER TABLE "{safe_table}" ADD COLUMN "{safe_col}" {ddl}')
            except sqlite3.OperationalError as e:
                if "duplicate column" in str(e).lower():
                    continue  # Another process added it concurrently
                raise


def init_db() -> None:
    """Inicializa todas las tablas necesarias en avenor.db

    Note: prematch_value_signals and fixtures_results tables are created
    by pipeline scripts (e.g. compute_prematch_value_signals.py,
    papertrade_value_signals.py), not by init_db().
    """
    from backend import models  # importación diferida (evita bucles)
    from backend.services.odds_snapshots_service import ensure_odds_snapshots_schema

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
        _ensure_columns(
            cursor,
            "analisis",
            {
                "partido_id": "INTEGER",
                "equipo_local": "TEXT",
                "equipo_visitante": "TEXT",
                "probabilidad_local": "REAL",
                "probabilidad_empate": "REAL",
                "probabilidad_visitante": "REAL",
                "confianza": "REAL",
                "kelly_stake": "REAL",
                "recomendacion": "TEXT",
                "stats_local": "TEXT",
                "stats_visitante": "TEXT",
                "kelly_json": "TEXT",
                "fecha_analisis": "DATETIME",
            },
        )
        _migrate_analisis_fecha_analisis_to_datetime(conn)
        ensure_odds_snapshots_schema(conn)

        conn.commit()

def _migrate_analisis_fecha_analisis_to_datetime(conn: sqlite3.Connection) -> None:
    """
    SQLite no permite ALTER COLUMN TYPE. Si analisis.fecha_analisis quedó como TEXT,
    reconstruimos la tabla preservando columnas y FKs, cambiando solo el tipo a DATETIME.
    """
    cur = conn.cursor()
    cur.execute("PRAGMA table_info(analisis);")
    info = cur.fetchall()
    if not info:
        return

    # PRAGMA table_info: (cid, name, type, notnull, dflt_value, pk)
    col_types = {row[1]: (row[2] or "").upper().strip() for row in info}
    current = col_types.get("fecha_analisis", "")
    if current == "DATETIME" or current == "":
        # Si ya está DATETIME, no hacemos nada.
        # Si no existe (""), lo maneja ensure_columns (y quedará DATETIME).
        return

    if current != "TEXT":
        # Si es otro tipo, no tocamos automáticamente.
        return

    # Obtener FKs existentes para recrearlas
    cur.execute("PRAGMA foreign_key_list(analisis);")
    fk_rows = cur.fetchall()
    fk_by_id = {}
    for r in fk_rows:
        # (id, seq, table, from, to, on_update, on_delete, match)
        fk_by_id.setdefault(r[0], []).append(r)

    fk_clauses = []
    for fk_id, rows in fk_by_id.items():
        rows = sorted(rows, key=lambda x: x[1])
        ref_table = rows[0][2]
        from_cols = [x[3] for x in rows]
        to_cols = [x[4] for x in rows]
        clause = f"FOREIGN KEY({', '.join(from_cols)}) REFERENCES {ref_table}({', '.join(to_cols)})"
        on_update = (rows[0][5] or "").upper()
        on_delete = (rows[0][6] or "").upper()
        if on_update and on_update != "NO ACTION":
            clause += f" ON UPDATE {rows[0][5]}"
        if on_delete and on_delete != "NO ACTION":
            clause += f" ON DELETE {rows[0][6]}"
        fk_clauses.append(clause)

    # PK columns (soporta PK compuesta)
    pk_cols = [row[1] for row in sorted(info, key=lambda r: r[5]) if row[5]]

    col_defs = []
    for cid, name, ctype, notnull, dflt_value, pk in info:
        new_type = "DATETIME" if name == "fecha_analisis" else (ctype or "")
        parts = [name]
        if new_type:
            parts.append(new_type)
        if notnull:
            parts.append("NOT NULL")
        if dflt_value is not None:
            parts.append(f"DEFAULT {dflt_value}")
        if pk and len(pk_cols) == 1:
            parts.append("PRIMARY KEY")
        col_defs.append(" ".join(parts))

    table_constraints = []
    if len(pk_cols) > 1:
        table_constraints.append(f"PRIMARY KEY({', '.join(pk_cols)})")
    table_constraints.extend(fk_clauses)

    cols_csv = ", ".join([row[1] for row in info])
    create_sql = f"CREATE TABLE analisis__new ({', '.join(col_defs + table_constraints)})"

    try:
        conn.execute("PRAGMA foreign_keys=OFF;")
        log.info("Migrating analisis.fecha_analisis from TEXT to DATETIME")
        cur.execute("ALTER TABLE analisis RENAME TO analisis__old;")
        cur.execute(create_sql)
        cur.execute(f"INSERT INTO analisis__new ({cols_csv}) SELECT {cols_csv} FROM analisis__old;")
        cur.execute("DROP TABLE analisis__old;")
        cur.execute("ALTER TABLE analisis__new RENAME TO analisis;")
        conn.commit()
        log.info("Migration analisis.fecha_analisis completed successfully")
    except Exception as exc:
        log.error("Migration analisis.fecha_analisis failed: %s", exc)
        conn.rollback()
        # Best-effort recovery: restore original table if possible.
        try:
            cur.execute("DROP TABLE IF EXISTS analisis__new;")
            # Only rename back if analisis__old exists and analisis doesn't
            tables = {
                r[0]
                for r in cur.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name IN ('analisis', 'analisis__old')"
                ).fetchall()
            }
            if "analisis__old" in tables and "analisis" not in tables:
                cur.execute("ALTER TABLE analisis__old RENAME TO analisis;")
            conn.commit()
        except Exception as recovery_exc:
            log.error("Migration recovery also failed: %s", recovery_exc)
            conn.rollback()
        raise
    finally:
        conn.execute("PRAGMA foreign_keys=ON;")

def get_db():
    """Provee una sesión de base de datos para FastAPI dependency injection"""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

