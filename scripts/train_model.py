import os
import logging
import pandas as pd
from xgboost import XGBClassifier
from sklearn.model_selection import train_test_split
from sklearn.metrics import accuracy_score, classification_report
from joblib import dump

CSV_IN = "ml_model/datasets/historical_data.csv"
MODEL_OUT = "ml_model/artifacts/modelo_xgboost.joblib"
LOG_FILE = "ml_model/logs/training_log.txt"

# Crear carpeta de logs si no existe
os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)
logging.basicConfig(filename=LOG_FILE, level=logging.INFO)

def main():
    df = pd.read_csv(CSV_IN)
    X = df.drop(columns=["resultado"])
    y = df["resultado"]

    # ✅ Convertir columnas tipo texto a numéricas (por ejemplo, "liga")
    for col in X.select_dtypes(include=["object"]).columns:
        X[col] = X[col].astype("category").cat.codes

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
