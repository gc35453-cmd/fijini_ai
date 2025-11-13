import sys, os
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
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