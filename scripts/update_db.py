# scripts/update_db.py
import sqlite3
import os
import sys
sys.path.append(os.path.dirname(os.path.dirname(__file__)))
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
