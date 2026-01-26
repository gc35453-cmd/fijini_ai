import os
import pandas as pd
import matplotlib.pyplot as plt
import seaborn as sns
from joblib import load
from sklearn.metrics import (
    accuracy_score,
    confusion_matrix,
    classification_report,
    roc_auc_score,
)

# === Configuración ===
import json
from sklearn.model_selection import train_test_split

CSV_PATH = os.getenv("DATASET_PATH", "ml_model/datasets/historical_data.csv")
MODEL_PATH = os.getenv("MODEL_PATH", "ml_model/artifacts/modelo_xgboost.joblib")
LOG_PATH = os.getenv("TRAIN_LOG_PATH", "ml_model/logs/training_log.txt")
FEATURES_CFG = os.getenv("FEATURES_CONFIG", "ml_model/datasets/features_config.json")

def _validate_and_build_xy(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.Series]:
    # Cargar features esperadas (mismo contrato que train_model.py)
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

    # Normalizar "liga" como ID numérico (consistente con training)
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
            f"Columnas categóricas no soportadas en evaluación: {obj_cols}. "
            "Normalizarlas en el dataset (idealmente a IDs numéricos) antes de evaluar."
        )

    return X, y

def main():
    print("📊 Evaluando modelo XGBoost...\n")

    df = pd.read_csv(CSV_PATH)
    model = load(MODEL_PATH)
    # Asegurar directorios de logs (por si no existen)
    os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)

    X, y = _validate_and_build_xy(df)

    # Holdout consistente con train_model.py
    _, Xte, _, yte = train_test_split(
        X, y, test_size=0.2, random_state=42, stratify=y
    )

    y_pred = model.predict(Xte)
    y_proba = model.predict_proba(Xte)

    # === Métricas básicas (sobre holdout) ===
    acc = accuracy_score(yte, y_pred)
    print(f"✅ Precisión holdout (test_size=0.2): {acc:.4f}\n")

    print("📈 Reporte de clasificación (holdout):\n")
    print(classification_report(yte, y_pred, target_names=["Local", "Empate", "Visitante"]))

    # === Matriz de confusión ===
    cm = confusion_matrix(yte, y_pred)
    cm_df = pd.DataFrame(cm, index=["Local", "Empate", "Visitante"], columns=["Local", "Empate", "Visitante"])
    print("📊 Matriz de confusión (holdout):\n", cm_df)

    plt.figure(figsize=(6, 5))
    sns.heatmap(cm_df, annot=True, fmt="d", cmap="Blues")
    plt.title("Matriz de confusión - Fijini.ai (Holdout)")
    plt.ylabel("Real")
    plt.xlabel("Predicción")
    plt.tight_layout()
    plt.savefig("ml_model/logs/confusion_matrix.png")
    plt.close()

    # === Importancia de características ===
    try:
        importances = model.feature_importances_
        feature_names = list(X.columns)
        imp_df = pd.DataFrame({"Feature": feature_names, "Importance": importances})
        imp_df = imp_df.sort_values("Importance", ascending=False)

        print("\n🔍 Importancia de características (Top 10):")
        print(imp_df.head(10).to_string(index=False))

        plt.figure(figsize=(8, 6))
        sns.barplot(
            data=imp_df.head(10),
            x="Importance",
            y="Feature",
            hue="Feature",
            palette="viridis",
            legend=False,
        )
        plt.title("Top 10 Features más importantes")
        plt.tight_layout()
        plt.savefig("ml_model/logs/feature_importance.png")
        plt.close()
    except Exception as e:
        print(f"No se pudo calcular importancia de features: {e}")

    # === ROC-AUC general (holdout) ===
    try:
        auc = roc_auc_score(yte, y_proba, multi_class="ovr")
        print(f"\n💡 AUC promedio (One-vs-Rest, holdout): {auc:.4f}")
    except Exception as e:
        print(f"\nℹ️ AUC no disponible en holdout (posible falta de clases en yte o tamaño chico): {e}")

    # === Guardar log ===
    with open(LOG_PATH, "a", encoding="utf-8") as logf:
        logf.write(f"\n=== Evaluación modelo (HOLDOUT) ===\n")
        logf.write(f"Accuracy_holdout: {acc:.4f}\n")
        logf.write(f"Confusion matrix (holdout):\n{cm_df}\n\n")

    print("\n✅ Evaluación completada. Resultados guardados en 'ml_model/logs/'")

if __name__ == "__main__":
    main()