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
CSV_PATH = os.getenv("DATASET_PATH", "ml_model/datasets/historical_data.csv")
MODEL_PATH = os.getenv("MODEL_PATH", "ml_model/artifacts/modelo_xgboost.joblib")
LOG_PATH = os.getenv("TRAIN_LOG_PATH", "ml_model/logs/training_log.txt")

def main():
    print("📊 Evaluando modelo XGBoost...\n")

    # Cargar dataset y modelo
    df = pd.read_csv(CSV_PATH)
    model = load(MODEL_PATH)

    X = df.drop(columns=["resultado"])
    y = df["resultado"]
    # ✅ Convertir columnas tipo texto a categorías numéricas
    for col in X.select_dtypes(include=["object"]).columns:
        X[col] = X[col].astype("category").cat.codes

    y_pred = model.predict(X)
    y_proba = model.predict_proba(X)

    # === Métricas básicas ===
    acc = accuracy_score(y, y_pred)
    print(f"✅ Precisión global: {acc:.4f}\n")

    print("📈 Reporte de clasificación:\n")
    print(classification_report(y, y_pred, target_names=["Local", "Empate", "Visitante"]))

    # === Matriz de confusión ===
    cm = confusion_matrix(y, y_pred)
    cm_df = pd.DataFrame(cm, index=["Local", "Empate", "Visitante"], columns=["Local", "Empate", "Visitante"])
    print("📊 Matriz de confusión:\n", cm_df)

    plt.figure(figsize=(6, 5))
    sns.heatmap(cm_df, annot=True, fmt="d", cmap="Blues")
    plt.title("Matriz de confusión - Fijini.ai")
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
        sns.barplot(x="Importance", y="Feature", data=imp_df.head(10), palette="viridis")
        plt.title("Top 10 Features más importantes")
        plt.tight_layout()
        plt.savefig("ml_model/logs/feature_importance.png")
        plt.close()
    except Exception as e:
        print(f"No se pudo calcular importancia de features: {e}")

    # === ROC-AUC general (opcional para clasificación multiclase) ===
    try:
        auc = roc_auc_score(y, y_proba, multi_class="ovr")
        print(f"\n💡 AUC promedio (One-vs-Rest): {auc:.4f}")
    except Exception:
        pass

    # === Guardar log ===
    with open(LOG_PATH, "a", encoding="utf-8") as logf:
        logf.write(f"\n=== Evaluación modelo ===\n")
        logf.write(f"Accuracy: {acc:.4f}\n")
        logf.write(f"Confusion matrix:\n{cm_df}\n\n")

    print("\n✅ Evaluación completada. Resultados guardados en 'ml_model/logs/'")

if __name__ == "__main__":
    main()
