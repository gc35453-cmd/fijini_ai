import os
import logging
import pandas as pd
import sys
import json

FEATURES_CFG = os.getenv("FEATURES_CONFIG", "ml_model/datasets/features_config.json")

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

from xgboost import XGBClassifier
from sklearn.model_selection import train_test_split
from sklearn.metrics import accuracy_score, classification_report
from joblib import dump

# === Configuración (vía env vars, consistente con evaluate_model.py) ===
CSV_IN = os.getenv("DATASET_PATH", "ml_model/datasets/historical_data.csv")
MODEL_OUT = os.getenv("MODEL_PATH", "ml_model/artifacts/modelo_xgboost.joblib")
LOG_FILE = os.getenv("TRAIN_LOG_PATH", "ml_model/logs/training_log.txt")

# Crear carpeta de logs si no existe
os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)
logging.basicConfig(filename=LOG_FILE, level=logging.INFO)

def main():
    df = pd.read_csv(CSV_IN)
    with open(FEATURES_CFG, "r", encoding="utf-8") as f:
        features = json.load(f)["features"]
    missing = [f for f in features if f not in df.columns]
    if missing:
        raise ValueError(f"CSV inválido: faltan columnas features {missing}")
    
    extras = [c for c in df.columns if c not in set(features + ["resultado"])]
    if extras:
        raise ValueError(f"CSV inválido: sobran columnas no esperadas {extras}")
    
    X = df[features].copy()
    y = df["resultado"]

    # Normalizar "liga" como ID numérico (consistente con feature_builder)
    if "liga" in X.columns:
        liga_num = pd.to_numeric(X["liga"], errors="coerce")
        if liga_num.isna().any():
            ejemplos = X.loc[liga_num.isna(), "liga"].astype(str).head(5).tolist()
            raise ValueError(
                f'Columna "liga" debe ser numérica (liga_id). Ejemplos no numéricos: {ejemplos}'
            )
        X["liga"] = liga_num.astype(int)
    
    # No permitir conversiones silenciosas para otras columnas de texto
    obj_cols = [c for c in X.select_dtypes(include=["object"]).columns if c != "liga"]
    if obj_cols:
        raise ValueError(
            f"Columnas categóricas no soportadas en entrenamiento: {obj_cols}. "
            "Normalizarlas en el dataset (idealmente a IDs numéricos) antes de entrenar."
        )

    Xtr, Xte, ytr, yte = train_test_split(
        X, y, test_size=0.2, random_state=42, stratify=y
    )

    model = XGBClassifier(
        objective="multi:softprob",
        num_class=3,
        eval_metric="mlogloss",
        learning_rate=0.08,
        n_estimators=400,
        max_depth=6,
        subsample=0.9,
        colsample_bytree=0.9
    )

    model.fit(Xtr, ytr)

    ypred = model.predict(Xte)
    acc = accuracy_score(yte, ypred)
    logging.info(f"ACC={acc:.4f}")
    logging.info("\n" + classification_report(yte, ypred))
    print(f"✅ Modelo guardado en {MODEL_OUT} – ACC={acc:.4f}")

    dump(model, MODEL_OUT)

if __name__ == "__main__":
    main()
