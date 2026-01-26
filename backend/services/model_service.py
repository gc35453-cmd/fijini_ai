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
        missing = []
        if not Path(MODEL_PATH).exists():
            missing.append(f"MODEL_PATH={MODEL_PATH}")
        if not Path(FEATURES_CFG).exists():
            missing.append(f"FEATURES_CONFIG={FEATURES_CFG}")

        if missing:
            raise FileNotFoundError("Artefactos ML faltantes: " + ", ".join(missing))

        _model = load(MODEL_PATH)

        with open(FEATURES_CFG, "r", encoding="utf-8") as f:
            cfg = json.load(f)

        features = cfg.get("features")
        if not isinstance(features, list) or not features:
            raise ValueError(
                f"FEATURES_CONFIG inválido: falta 'features' como lista no vacía ({FEATURES_CFG})"
            )

        _features = features

    return _model, _features

def predict_proba_from_dict(feature_dict: Dict[str, Any]) -> Dict[str, float]:
    model, features = load_model()

    # Asegurar todas las columnas (NO default silencioso para "liga"):
    row: Dict[str, Any] = {}
    for f in features:
        if f == "liga":
            row[f] = feature_dict.get(f, None)
        else:
            row[f] = feature_dict.get(f, 0)

    # Validar/coaccionar "liga" a ID numérico (contrato: obligatorio para inferencia)
    if "liga" in row:
        v = row["liga"]
        if v is None or v == "":
            raise ValueError('Falta "liga" (liga_id) para inferencia; es obligatorio.')

        if isinstance(v, (int, float)):
            row["liga"] = int(v)
        elif isinstance(v, str):
            try:
                num = float(v)
            except ValueError:
                raise ValueError('Columna "liga" debe ser numérica (liga_id).')
            if num != num:  # NaN
                raise ValueError('Columna "liga" debe ser numérica (liga_id).')
            row["liga"] = int(num)
        else:
            raise ValueError('Columna "liga" debe ser numérica (liga_id).')

    # No permitir strings en otras features (alineado con train_model.py)
    obj_feats = [k for k, v in row.items() if isinstance(v, str) and k != "liga"]
    if obj_feats:
        raise ValueError(
            f"Features categóricas no soportadas en inferencia: {obj_feats}. "
            "Normalizarlas a IDs numéricos antes de predecir."
        )

    X = pd.DataFrame([row])
    proba = model.predict_proba(X)[0]
    return {"local": float(proba[0]), "empate": float(proba[1]), "visitante": float(proba[2])}
