# backend/routers/ml_admin.py
from fastapi import APIRouter, HTTPException
from typing import Dict, Any
import os
import json
import subprocess
from pathlib import Path

from backend.services.model_service import load_model, predict_proba_from_dict

router = APIRouter(prefix="/ml", tags=["ML Admin"])

MODEL_PATH = os.getenv("MODEL_PATH", "ml_model/artifacts/modelo_xgboost.joblib")
FEATURES_CFG = os.getenv("FEATURES_CONFIG", "ml_model/datasets/features_config.json")
TRAIN_LOG = os.getenv("TRAIN_LOG_PATH", "ml_model/logs/training_log.txt")

# Cache simple para "descargar" el modelo de memoria si queremos recargarlo
_model_cache = {"loaded": False}

@router.get("/status")
def ml_status():
    """
    Verifica si el modelo puede cargarse correctamente.
    """
    try:
        load_model()  # si no existe o falla, lanzará excepción
        _model_cache["loaded"] = True
        return {"ok": True, "model": "loaded", "path": MODEL_PATH}
    except Exception as e:
        _model_cache["loaded"] = False
        return {"ok": False, "model": "not_loaded", "error": str(e), "path": MODEL_PATH}

@router.post("/predict")
def ml_predict(features: Dict[str, Any]):
    """
    Predicción de prueba con un JSON de features.
    Devuelve probabilidades {local, empate, visitante}.
    """
    try:
        proba = predict_proba_from_dict(features)
        return {"ok": True, "probabilidades": proba}
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Error de predicción: {e}")

@router.post("/generate-dataset")
def generate_dataset():
    """
    Ejecuta el script que construye el CSV desde la DB.
    """
    try:
        r = subprocess.run(
            ["python", "scripts/generate_dataset.py"],
            check=False, capture_output=True, text=True
        )
        if r.returncode != 0:
            raise RuntimeError(r.stderr.strip() or "Fallo al generar dataset.")
        return {"ok": True, "stdout": r.stdout}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/train")
def train_model():
    """
    Ejecuta el script que entrena y guarda el modelo (joblib).
    """
    try:
        r = subprocess.run(
            ["python", "scripts/train_model.py"],
            check=False, capture_output=True, text=True
        )
        if r.returncode != 0:
            raise RuntimeError(r.stderr.strip() or "Fallo al entrenar.")
        return {"ok": True, "stdout": r.stdout, "model_path": MODEL_PATH}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/reload")
def reload_model():
    """
    Fuerza a recargar el modelo en caliente.
    Útil luego de /ml/train.
    """
    try:
        # "Descargar" el cache interno de model_service reimportando módulo
        import importlib, backend.services.model_service as ms
        importlib.reload(ms)
        ms._model = None   # limpiar reference
        ms._features = None
        load_model()       # volver a cargar
        _model_cache["loaded"] = True
        return {"ok": True, "reloaded": True, "path": MODEL_PATH}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"No se pudo recargar: {e}")

@router.get("/metrics")
def get_metrics():
    """
    Lee métricas simples desde el log de entrenamiento.
    """
    path = Path(TRAIN_LOG)
    if not path.exists():
        return {"ok": False, "message": "Aún no hay entrenamiento registrado."}
    try:
        # Devolvemos las últimas ~100 líneas
        lines = path.read_text(encoding="utf-8").strip().splitlines()[-100:]
        return {"ok": True, "lines": lines}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
