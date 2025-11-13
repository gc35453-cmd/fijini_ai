"""
scheduler_service.py
----------------------------------
Servicio para planificar tareas automáticas de mantenimiento y entrenamiento del modelo ML.

✅ Compatibilidad: Python 3.12.8
✅ Control total desde .env (variable: ML_SCHEDULER_ENABLED)
✅ Evita ejecutar scripts automáticamente al iniciar el backend si está desactivado
"""
import os
import sys
import subprocess
import logging
from datetime import datetime, timedelta
from apscheduler.schedulers.background import BackgroundScheduler

# --------------------------------------------------------------------------
# Configuración de logging
# --------------------------------------------------------------------------
log = logging.getLogger("scheduler_service")
log.setLevel(logging.INFO)

# Mostrar logs también en la consola si no hay handlers activos
if not log.handlers:
    console_handler = logging.StreamHandler()
    console_handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
    log.addHandler(console_handler)

_scheduler = None  # Instancia global del programador
RETRAIN_INTERVAL_DAYS = 7  # Cada cuántos días reentrenar el modelo


# --------------------------------------------------------------------------
# Funciones internas
# --------------------------------------------------------------------------
def _job_retrain():
    """
    Tarea programada para regenerar el dataset y reentrenar el modelo.
    Se ejecuta solo si la variable ML_SCHEDULER_ENABLED está activada.
    """
    try:
        log.info("Ejecutando tarea programada de reentrenamiento...")

        # Generar nuevo dataset
        subprocess.run([sys.executable, "scripts/generate_dataset.py"], check=False)

        # Entrenar modelo actualizado
        subprocess.run([sys.executable, "scripts/train_model.py"], check=False)

        log.info("✅ Reentrenamiento completado correctamente.")

    except Exception as e:
        log.error(f"❌ Error durante el reentrenamiento automático: {e}")


# --------------------------------------------------------------------------
# Scheduler principal
# --------------------------------------------------------------------------
def start_scheduler():
    """
    Inicia el scheduler si está habilitado por configuración.
    Controlado por la variable de entorno ML_SCHEDULER_ENABLED.
    """
    global _scheduler

    # 🔒 Protección: Solo inicia si está habilitado
    if os.getenv("ML_SCHEDULER_ENABLED", "false").lower() != "true":
        log.info("Scheduler ML deshabilitado por configuración (.env).")
        return

    if _scheduler is not None:
        log.info("Scheduler ML ya se encuentra en ejecución.")
        return

    _scheduler = BackgroundScheduler()

    # Programar primera ejecución dentro de 10 segundos, luego cada X días
    _scheduler.add_job(
        _job_retrain,
        "interval",
        days=RETRAIN_INTERVAL_DAYS,
        next_run_time=datetime.now() + timedelta(seconds=10),
    )

    _scheduler.start()
    log.info("🧠 Scheduler ML iniciado correctamente.")


# --------------------------------------------------------------------------
# Función auxiliar para detenerlo (por testing o reinicio)
# --------------------------------------------------------------------------
def stop_scheduler():
    """Detiene el scheduler en ejecución."""
    global _scheduler
    if _scheduler:
        _scheduler.shutdown()
        _scheduler = None
        log.info("Scheduler ML detenido correctamente.")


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

    if os.getenv("ML_SCHEDULER_ENABLED", "false").lower() == "true":
        print("🧠 Iniciando scheduler manual (modo desarrollo)...")
        start_scheduler()
    else:
        print("⚠️ Scheduler ML deshabilitado por configuración (.env).")
