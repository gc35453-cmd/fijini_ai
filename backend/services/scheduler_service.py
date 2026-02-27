"""
scheduler_service.py
----------------------------------
Servicio para planificar tareas automáticas de mantenimiento.

✅ Compatibilidad: Python 3.12.8
✅ Control total desde .env (variables: SCHEDULER_ENABLED / ML_SCHEDULER_ENABLED)
✅ Evita ejecutar scripts automáticamente al iniciar el backend si está desactivado

Nota: _job_retrain y _run_script fueron eliminados (scripts/generate_dataset.py y
scripts/train_model.py ya no existen). El scheduler se conserva como infraestructura
para futuras tareas programadas.
"""
import logging
from apscheduler.schedulers.background import BackgroundScheduler

from backend.config import is_scheduler_enabled

logger = logging.getLogger(__name__)
_scheduler = None  # Instancia global del programador


# --------------------------------------------------------------------------
# Scheduler principal
# --------------------------------------------------------------------------
def start_scheduler():
    """
    Inicia el scheduler si está habilitado por configuración.
    Controlado por las variables SCHEDULER_ENABLED / ML_SCHEDULER_ENABLED.

    Actualmente no registra ningún job (los jobs de reentrenamiento fueron
    eliminados junto con los scripts V1). Se conserva la infraestructura
    para futuras tareas programadas.
    """
    global _scheduler

    if not is_scheduler_enabled():
        logger.info("Scheduler ML deshabilitado por configuración (.env).")
        return

    if _scheduler is not None:
        logger.info("Scheduler ML ya se encuentra en ejecución.")
        return

    _scheduler = BackgroundScheduler()
    _scheduler.start()
    logger.info("Scheduler iniciado (sin jobs registrados).")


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
