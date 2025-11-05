# backend/services/model_service.py
import os, json, logging
import pandas as pd
from joblib import load
from typing import Dict, Any
from pathlib import Path

log = logging.getLogger(__name__)

MODEL_PATH = os.getenv("MODEL_PATH", "ml_model/artifacts/modelo_xgboost.joblib")
FEATURES_CFG = os.getenv("FEATURES_CONFIG", "ml_model/datasets/features_config.json")

_model = None
_features = None

def load_model():
    global _model, _features
    if _model is None:
        if not Path(MODEL_PATH).exists():
            raise FileNotFoundError(f"Modelo no encontrado: {MODEL_PATH}")
        _model = load(MODEL_PATH)
        with open(FEATURES_CFG, "r", encoding="utf-8") as f:
            _features = json.load(f)["features"]
    return _model, _features

def predict_proba_from_dict(feature_dict: Dict[str, Any]) -> Dict[str, float]:
    model, features = load_model()
    # Asegurar todas las columnas:
    row = {f: feature_dict.get(f, 0) for f in features}
    X = pd.DataFrame([row])
    proba = model.predict_proba(X)[0]
    # Clases: 0 Local, 1 Empate, 2 Visitante (objetivo)
    return {"local": float(proba[0]), "empate": float(proba[1]), "visitante": float(proba[2])}
