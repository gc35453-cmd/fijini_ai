# backend/routers/ml_admin.py
from fastapi import APIRouter, Depends, HTTPException
from typing import Dict, Any
import os
import subprocess
from pathlib import Path
import sys
import importlib
from backend.services.model_service import load_model, predict_proba_from_dict
from backend.deps.auth import require_admin

router = APIRouter(
    prefix="/ml",
    tags=["ML Admin"],
    dependencies=[Depends(require_admin)],
)

MODEL_PATH = os.getenv("MODEL_PATH", "ml_model/artifacts/modelo_xgboost.joblib")
FEATURES_CFG = os.getenv("FEATURES_CONFIG", "ml_model/datasets/features_config.json")
TRAIN_LOG = os.getenv("TRAIN_LOG_PATH", "ml_model/logs/training_log.txt")

# Carpeta raíz del proyecto (la que contiene backend/, scripts/, ml_model/, etc.)
ROOT_DIR = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT_DIR / "scripts"

# Cache simple para saber si el modelo está cargado
_model_cache = {"loaded": False}

def _run_ml_script(script_name: str) -> str:
    script_cmd = f"scripts/{script_name}"
    script_path = ROOT_DIR / script_cmd

    if not script_path.exists():
        raise RuntimeError(f"Script no encontrado: {script_path}")

    result = subprocess.run(
        [sys.executable, script_cmd],
        check=False,
        capture_output=True,
        text=True,
    )

    if result.returncode != 0:
        msg = (result.stderr or result.stdout or "").strip()
        if not msg:
            msg = "Error desconocido ejecutando script."
        raise RuntimeError(msg)

    return result.stdout

@router.get("/status")
def ml_status():
    try:
        load_model()
        _model_cache["loaded"] = True
        return {
            "ok": True,
            "model": "loaded",
            # legacy (tests/compat):
            "path": MODEL_PATH,
            # nuevas:
            "model_path": MODEL_PATH,
            "features_config_path": FEATURES_CFG,
        }
    except Exception as e:
        _model_cache["loaded"] = False
        return {
            "ok": False,
            "model": "not_loaded",
            "error": str(e),
            # legacy (tests/compat):
            "path": MODEL_PATH,
            # nuevas:
            "model_path": MODEL_PATH,
            "features_config_path": FEATURES_CFG,
        }

@router.post("/predict")
def ml_predict(features: Dict[str, Any]):
    try:
        proba = predict_proba_from_dict(features)
        _model_cache["loaded"] = True
        return {"ok": True, "probabilidades": proba}

    except FileNotFoundError as e:
        _model_cache["loaded"] = False
        raise HTTPException(status_code=503, detail=f"Modelo no disponible: {e}")

    except ValueError as e:
        # Si el ValueError viene de configuración del servidor, tratarlo como "modelo no disponible"
        msg = str(e)
        if "FEATURES_CONFIG inválido" in msg:
            _model_cache["loaded"] = False
            raise HTTPException(status_code=503, detail=f"Modelo no disponible: {msg}")

        # Si es por features inválidos (input), es 400
        raise HTTPException(status_code=400, detail=f"Error de predicción: {msg}")

    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Error de predicción: {e}")

@router.post("/generate-dataset")
def generate_dataset():
    """
    Ejecuta el script que construye el CSV desde la DB.
    """
    try:
        stdout = _run_ml_script("generate_dataset.py")
        return {"ok": True, "stdout": stdout}
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Error generando dataset: {e}",
        )

@router.post("/train")
def train_model_endpoint():
    """
    Ejecuta el entrenamiento del modelo vía subprocess.
    """
    try:
        stdout = _run_ml_script("train_model.py")
        return {
    "ok": True,
    "stdout": stdout,
    "model_path": MODEL_PATH,
    "features_config_path": FEATURES_CFG,
}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error entrenando modelo: {e}")

@router.post("/reload")
def reload_model():
    """
    Fuerza a recargar el modelo en caliente.
    Útil luego de /ml/train.
    """
    try:
        import importlib
        import backend.services.model_service as ms

        importlib.reload(ms)
        ms._model = None   # limpiar referencia interna
        ms._features = None
        load_model()       # volver a cargar
        _model_cache["loaded"] = True
        return {"ok": True, "reloaded": True, "path": MODEL_PATH}
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"No se pudo recargar: {e}",
        )


@router.get("/metrics")
def get_metrics():
    """
    Lee métricas simples desde el log de entrenamiento.
    """
    path = Path(TRAIN_LOG)
    if not path.exists():
        return {"ok": False, "message": "Aún no hay entrenamiento registrado."}
    try:
        lines = path.read_text(encoding="utf-8").strip().splitlines()[-100:]
        return {"ok": True, "lines": lines}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
