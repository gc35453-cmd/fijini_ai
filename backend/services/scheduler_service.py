"""
scheduler_service.py
----------------------------------
Servicio para planificar tareas automáticas de mantenimiento y entrenamiento del modelo ML.

✅ Compatibilidad: Python 3.12.8
✅ Control total desde .env (variables: SCHEDULER_ENABLED / ML_SCHEDULER_ENABLED)
✅ Evita ejecutar scripts automáticamente al iniciar el backend si está desactivado
"""
import os
import sys
import subprocess
import logging
from datetime import datetime, timedelta, timezone
from apscheduler.schedulers.background import BackgroundScheduler

from backend.config import is_scheduler_enabled

logger = logging.getLogger(__name__)
_scheduler = None  # Instancia global del programador
RETRAIN_INTERVAL_DAYS = 7  # Cada cuántos días reentrenar el modelo
SCRIPT_TIMEOUT_SECONDS = int(os.getenv("ML_SCRIPT_TIMEOUT_SECONDS", "300"))
MAX_SUBPROCESS_OUTPUT_CHARS = 2000


def _truncate_output(value: object, max_chars: int = MAX_SUBPROCESS_OUTPUT_CHARS) -> str:
    if value is None:
        return ""
    text = str(value)
    return text[:max_chars]


# --------------------------------------------------------------------------
# Funciones internas
# --------------------------------------------------------------------------
def _run_script(script_relpath: str) -> subprocess.CompletedProcess:
    """
    Ejecuta un script y valida su resultado.
    Retorna el CompletedProcess si OK, o lanza RuntimeError si rc != 0.
    """
    cmd = [sys.executable, script_relpath]
    try:
        result = subprocess.run(
            cmd,
            check=False,
            capture_output=True,
            text=True,
            timeout=SCRIPT_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired as exc:
        stdout = _truncate_output(getattr(exc, "stdout", "")).strip()
        stderr = _truncate_output(getattr(exc, "stderr", "")).strip()
        details = stderr or stdout or "Sin salida de error/stdout."
        raise RuntimeError(
            f"{script_relpath} excedió el timeout ({SCRIPT_TIMEOUT_SECONDS}s): {details}"
        ) from exc

    if result.returncode != 0:
        msg = _truncate_output((result.stderr or result.stdout or "")).strip()
        if not msg:
            msg = "Sin salida de error/stdout."
        raise RuntimeError(f"{script_relpath} falló (rc={result.returncode}): {msg}")

    return result


def _job_retrain():
    """
    Tarea programada para regenerar el dataset y reentrenar el modelo.
    """
    logger.info("Ejecutando tarea programada de reentrenamiento...")

    try:
        # 1) Generar dataset (si falla, abortar)
        _run_script("scripts/generate_dataset.py")
        logger.info("✅ Dataset regenerado correctamente.")

        # 2) Entrenar modelo (si falla, reportar error)
        _run_script("scripts/train_model.py")
        logger.info("✅ Modelo reentrenado correctamente.")

        logger.info("✅ Reentrenamiento completado correctamente.")

    except Exception as e:
        logger.error("❌ Error durante el reentrenamiento automático: %s", e)

# --------------------------------------------------------------------------
# Scheduler principal
# --------------------------------------------------------------------------
def start_scheduler():
    """
    Inicia el scheduler si está habilitado por configuración.
    Controlado por las variables SCHEDULER_ENABLED / ML_SCHEDULER_ENABLED.
    """
    global _scheduler

    # 🔒 Protección: Solo inicia si está habilitado
    if not is_scheduler_enabled():
        logger.info("Scheduler ML deshabilitado por configuración (.env).")
        return

    if _scheduler is not None:
        logger.info("Scheduler ML ya se encuentra en ejecución.")
        return

    _scheduler = BackgroundScheduler()

    # Programar primera ejecución dentro de 10 segundos, luego cada X días
    _scheduler.add_job(
        _job_retrain,
        "interval",
        days=RETRAIN_INTERVAL_DAYS,
        next_run_time=datetime.now(timezone.utc) + timedelta(seconds=10),
    )

    _scheduler.start()
    logger.info("🧠 Scheduler ML iniciado correctamente.")


# --------------------------------------------------------------------------
# Función auxiliar para detenerlo (por testing o reinicio)
# --------------------------------------------------------------------------
def stop_scheduler():
    """Detiene el scheduler en ejecución."""
    global _scheduler
    if _scheduler:
        _scheduler.shutdown()
        _scheduler = None
        logger.info("Scheduler ML detenido correctamente.")


# --------------------------------------------------------------------------
# Ejecución directa (modo manual)
# --------------------------------------------------------------------------
# --------------------------------------------------------------------------
# Ejecución directa (modo manual)
# --------------------------------------------------------------------------
if __name__ == "__main__":
    """
    Si se ejecuta manualmente desde consola, arranca temporalmente el scheduler.
    Ejemplo:
        python -m backend.services.scheduler_service
    """
    from dotenv import load_dotenv
    load_dotenv()

    if is_scheduler_enabled():
        print("🧠 Iniciando scheduler manual (modo desarrollo)...")
        start_scheduler()
    else:
        print("⚠️ Scheduler ML deshabilitado por configuración (.env).")
