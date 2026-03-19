import sqlite3
from pathlib import Path

DB = Path(__file__).resolve().parents[1] / "database" / "avenor.db"

con = sqlite3.connect(str(DB))
cur = con.cursor()

print("DB:", DB)

print("\n--- PRAGMA table_info(apuestas) ---")
cur.execute("PRAGMA table_info(apuestas);")
for row in cur.fetchall():
    print(row)

print("\n--- sqlite_master (CREATE TABLE apuestas) ---")
cur.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='apuestas';")
print(cur.fetchone())

con.close()
