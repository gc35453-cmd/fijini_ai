import sys
import os
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]

def _load_env_file(path: Path) -> None:
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        v = v.strip().strip('"').strip("'")
        os.environ.setdefault(k, v)

# Cargar .env para scripts CLI (Uvicorn usa --env-file, python no)
_load_env_file(ROOT_DIR / ".env")

# Mantener sys.path para imports del proyecto
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from backend.database import SessionLocal
from backend.services.dataset_service import construir_dataset_csv

CSV_OUT = "ml_model/datasets/historical_data.csv"
FEATURES_CFG = "ml_model/datasets/features_config.json"

def main():
    db = SessionLocal()
    try:
        path = construir_dataset_csv(db, CSV_OUT, FEATURES_CFG)
        print(f"Dataset generado: {path}")
    finally:
        db.close()

if __name__ == "__main__":
    main()
