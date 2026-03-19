# scripts/update_db.py
import sqlite3
import os
import sys
from pathlib import Path

# Añadir raíz del proyecto al sys.path
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

# Resolver DATABASE_PATH sin importar backend (evita depender de SECRET_KEY en import-time)
ENV_DATABASE_URL = os.getenv("DATABASE_URL")
if ENV_DATABASE_URL:
    if not ENV_DATABASE_URL.startswith("sqlite:///"):
        raise RuntimeError("DATABASE_URL debe ser sqlite:///... para este script.")
    raw_path = ENV_DATABASE_URL.replace("sqlite:///", "", 1)
    if not os.path.isabs(raw_path):
        raw_path = os.path.join(str(ROOT_DIR), raw_path)
    DATABASE_PATH = os.path.abspath(raw_path)
else:
    DATABASE_PATH = os.path.join(str(ROOT_DIR), "database", "avenor.db")

if not os.path.exists(DATABASE_PATH):
    print("❌ No se encontró la base de datos.")
    raise SystemExit(1)

def _backup_db(path: str) -> str:
    """
    Backup simple por copia del archivo SQLite antes de migraciones destructivas.
    """
    import shutil
    from datetime import datetime

    ts = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    backup_path = f"{path}.{ts}.bak"
    shutil.copy2(path, backup_path)
    return backup_path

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
        cur.execute("ALTER TABLE analisis RENAME TO analisis__old;")
        cur.execute(create_sql)
        cur.execute(f"INSERT INTO analisis__new ({cols_csv}) SELECT {cols_csv} FROM analisis__old;")
        cur.execute("DROP TABLE analisis__old;")
        cur.execute("ALTER TABLE analisis__new RENAME TO analisis;")
        conn.commit()
    except Exception:
        conn.rollback()
        # Best-effort rollback: si quedó old/new, intentamos restaurar.
        try:
            cur.execute("DROP TABLE IF EXISTS analisis__new;")
            cur.execute("ALTER TABLE analisis__old RENAME TO analisis;")
            conn.commit()
        except Exception:
            conn.rollback()
        raise
    finally:
        conn.execute("PRAGMA foreign_keys=ON;")

def _migrate_apuestas_not_null(conn: sqlite3.Connection) -> None:
    cur = conn.cursor()

    # 1) Verificar que exista la tabla
    cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='apuestas';")
    if cur.fetchone() is None:
        print("ℹ️ No existe la tabla 'apuestas'. Se omite migración.")
        return

    # 2) Inspeccionar esquema actual
    cur.execute("PRAGMA table_info(apuestas);")
    info = cur.fetchall()
    cols = [r[1] for r in info]
    notnull = {r[1]: int(r[3]) for r in info}  # r[3] = NOT NULL (0/1)

    expected = {"id", "usuario_id", "partido_id", "monto", "tipo", "estado"}
    missing = sorted(list(expected - set(cols)))
    extra = sorted(list(set(cols) - expected))
    if missing:
        print("❌ Faltan columnas requeridas en 'apuestas'. Abortando por seguridad.")
        print("   Faltan:", missing)
        print("   Encontradas:", cols)
        raise SystemExit(1)
    
    if extra:
        print("⚠️ Drift detectado en 'apuestas' (columnas extra). Se preservarán ignorándolas en la migración.")
        print("   Extra:", extra)

    # 3) Si ya está como queremos, no hacer nada
    if (
        notnull.get("usuario_id") == 1
        and notnull.get("partido_id") == 1
        and notnull.get("estado") == 1
    ):
        print("✅ 'apuestas' ya cumple NOT NULL en usuario_id/partido_id/estado. No se requiere migración.")
        return

    # 4) Precheck: no debe haber NULLs
    cur.execute("SELECT COUNT(*) FROM apuestas WHERE usuario_id IS NULL OR partido_id IS NULL;")
    if cur.fetchone()[0] != 0:
        print("❌ Hay filas con usuario_id/partido_id NULL. Corregir antes de migrar.")
        raise SystemExit(1)

    # 5) Rebuild de tabla (SQLite)
    print("🔧 Migrando tabla 'apuestas' para aplicar NOT NULL...")

    try:
        conn.execute("PRAGMA foreign_keys=OFF;")
        cur.execute("BEGIN;")

        cur.execute("ALTER TABLE apuestas RENAME TO apuestas__old;")

        cur.execute("""
        CREATE TABLE apuestas (
            id INTEGER PRIMARY KEY,
            usuario_id INTEGER NOT NULL,
            partido_id INTEGER NOT NULL,
            monto REAL NOT NULL,
            tipo TEXT NOT NULL,
            estado TEXT NOT NULL DEFAULT 'pendiente',
            FOREIGN KEY(usuario_id) REFERENCES usuarios(id),
            FOREIGN KEY(partido_id) REFERENCES partidos(id)
        );
        """)

        cur.execute("""
        INSERT INTO apuestas (id, usuario_id, partido_id, monto, tipo, estado)
        SELECT id, usuario_id, partido_id, monto, tipo, COALESCE(estado, 'pendiente')
        FROM apuestas__old;
        """)

        cur.execute("DROP TABLE apuestas__old;")
        cur.execute("COMMIT;")
        print("✅ Migración de 'apuestas' completada.")

    except Exception:
        cur.execute("ROLLBACK;")
        # Best-effort rollback
        try:
            cur.execute("DROP TABLE IF EXISTS apuestas;")
            cur.execute("ALTER TABLE apuestas__old RENAME TO apuestas;")
            conn.commit()
        except Exception:
            conn.rollback()
        raise
    finally:
        conn.execute("PRAGMA foreign_keys=ON;")

backup_path = _backup_db(DATABASE_PATH)
print(f"🛡️ Backup creado: {backup_path}")

with sqlite3.connect(DATABASE_PATH) as conn:
    cursor = conn.cursor()

    print(f"🔍 Verificando estructura de la tabla 'analisis' en {DATABASE_PATH}")

    # Obtener columnas actuales
    cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='analisis';")
    if cursor.fetchone() is None:
        print("❌ No existe la tabla 'analisis'. Ejecutá init_db/creación inicial antes.")
        sys.exit(1)
    
    cursor.execute("PRAGMA table_info('analisis');")
    columnas = [row[1] for row in cursor.fetchall()]

    print("📋 Columnas actuales:", columnas)

    # Si falta alguna columna, la añadimos
    nuevas_columnas = {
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
    }

    for col, tipo in nuevas_columnas.items():
        if col not in columnas:
            print(f"➕ Agregando columna '{col}' ({tipo})...")
            try:
                cursor.execute(f"ALTER TABLE analisis ADD COLUMN {col} {tipo};")
            except sqlite3.OperationalError as e:
                if "duplicate column name" in str(e).lower():
                    pass
                else:
                    raise

    conn.commit()
    _migrate_analisis_fecha_analisis_to_datetime(conn)
    conn.commit()

    _migrate_apuestas_not_null(conn)
    conn.commit()

    print("✅ Estructura de la tabla 'analisis' actualizada correctamente.")
    print("✅ Tabla 'apuestas' verificada/migrada (NOT NULL) correctamente.")
