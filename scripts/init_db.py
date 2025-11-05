# scripts/init_db.py
import os
import sys      
# 🧩 Permite que Python encuentre el paquete "backend" al ejecutarse desde /scripts
sys.path.append(os.path.dirname(os.path.dirname(__file__)))

from backend.database import init_db, DATABASE_PATH
import sqlite3


if __name__ == "__main__":
    print("🔧 Inicializando base de datos en:", os.path.abspath(DATABASE_PATH))
    init_db()

    # Mostrar confirmación visual de tablas creadas
    if os.path.exists(DATABASE_PATH):
        with sqlite3.connect(DATABASE_PATH) as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT name FROM sqlite_master WHERE type='table';")
            tablas = [t[0] for t in cursor.fetchall()]
        
        print("✅ Base de datos creada correctamente.")
        print("📊 Tablas detectadas:")
        for t in tablas:
            print("   •", t)
    else:
        print("❌ No se encontró el archivo de base de datos.")
