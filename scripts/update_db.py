# scripts/update_db.py
import sqlite3
import os
import sys
from pathlib import Path

# Añadir raíz del proyecto al sys.path
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.database import DATABASE_PATH

if not os.path.exists(DATABASE_PATH):
    print("❌ No se encontró la base de datos.")
    exit()

with sqlite3.connect(DATABASE_PATH) as conn:
    cursor = conn.cursor()

    print(f"🔍 Verificando estructura de la tabla 'analisis' en {DATABASE_PATH}")

    # Obtener columnas actuales
    cursor.execute("PRAGMA table_info(analisis);")
    columnas = [col[1] for col in cursor.fetchall()]

    print("📋 Columnas actuales:", columnas)

    # Si falta alguna columna, la añadimos
    nuevas_columnas = {
        "prediccion": "TEXT",
        "confianza": "REAL",
        "stats_local": "TEXT",
        "stats_visitante": "TEXT",
        "kelly": "TEXT",
        "timestamp": "TEXT"
    }

    for col, tipo in nuevas_columnas.items():
        if col not in columnas:
            print(f"➕ Agregando columna '{col}' ({tipo})...")
            cursor.execute(f"ALTER TABLE analisis ADD COLUMN {col} {tipo};")

    conn.commit()
    print("✅ Estructura de la tabla 'analisis' actualizada correctamente.")
