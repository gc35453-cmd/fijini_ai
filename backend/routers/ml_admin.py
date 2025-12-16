# backend/routers/ml_admin.py
from fastapi import APIRouter, HTTPException
from typing import Dict, Any
import os
import subprocess
from pathlib import Path
import sys
import importlib
from backend.services.model_service import load_model, predict_proba_from_dict

router = APIRouter(prefix="/ml", tags=["ML Admin"])

MODEL_PATH = os.getenv("MODEL_PATH", "ml_model/artifacts/modelo_xgboost.joblib")
FEATURES_CFG = os.getenv("FEATURES_CONFIG", "ml_model/datasets/features_config.json")
TRAIN_LOG = os.getenv("TRAIN_LOG_PATH", "ml_model/logs/training_log.txt")

# Carpeta raíz del proyecto (la que contiene backend/, scripts/, ml_model/, etc.)
ROOT_DIR = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT_DIR / "scripts"

# Cache simple para saber si el modelo está cargado
_model_cache = {"loaded": False}


def _run_ml_script(script_name: str) -> str:
    """
    Ejecuta un script de la carpeta scripts/ usando el mismo Python
    que está corriendo FastAPI. Devuelve el stdout, o lanza RuntimeError
    con el mensaje de error si algo falla.
    """
    script_path = SCRIPTS_DIR / script_name

    if not script_path.exists():
        raise RuntimeError(f"Script no encontrado: {script_path}")

    # Usamos sys.executable para asegurarnos de usar el mismo intérprete (venv)
    result = subprocess.run(
        [sys.executable, str(script_path)],
        cwd=str(ROOT_DIR),           # trabajamos siempre desde la raíz del proyecto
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
    """
    Verifica si el modelo puede cargarse correctamente.
    """
    try:
        load_model()  # si no existe o falla, lanzará excepción
        _model_cache["loaded"] = True
        return {"ok": True, "model": "loaded", "path": MODEL_PATH}
    except Exception as e:
        _model_cache["loaded"] = False
        return {
            "ok": False,
            "model": "not_loaded",
            "error": str(e),
            "path": MODEL_PATH,
        }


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
    Ejecuta el entrenamiento del modelo llamando directamente
    a scripts.train_model.main() dentro del mismo proceso.
    """
    try:
        # Aseguramos que la raíz del proyecto está en sys.path
        if str(ROOT_DIR) not in sys.path:
            sys.path.insert(0, str(ROOT_DIR))

        # Importamos (o recargamos) el módulo scripts.train_model
        module_name = "scripts.train_model"
        if module_name in sys.modules:
            train_module = importlib.reload(sys.modules[module_name])
        else:
            train_module = importlib.import_module(module_name)

        # Ejecutamos su función main()
        # (sabemos que existe porque el traceback anterior mostraba main())
        result = train_module.main()  # normalmente devuelve None y solo hace prints

        return {
            "ok": True,
            "message": "Modelo entrenado correctamente.",
            "model_path": MODEL_PATH,
        }
    except Exception as e:
        # Si algo falla dentro de train_model.py, devolvemos el error
        raise HTTPException(
            status_code=500,
            detail=f"Error entrenando modelo (scripts.train_model): {e}",
        )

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
