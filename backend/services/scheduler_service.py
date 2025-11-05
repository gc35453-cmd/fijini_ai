# backend/services/scheduler_service.py
import os, logging
from datetime import datetime, timedelta
from apscheduler.schedulers.background import BackgroundScheduler
from subprocess import run

RETRAIN_INTERVAL_DAYS = int(os.getenv("RETRAIN_INTERVAL_DAYS", "7"))
log = logging.getLogger(__name__)

_scheduler = None

def start_scheduler():
    global _scheduler
    if _scheduler: return
    _scheduler = BackgroundScheduler()
    _scheduler.add_job(_job_retrain, "interval", days=RETRAIN_INTERVAL_DAYS, next_run_time=datetime.now()+timedelta(seconds=10))
    _scheduler.start()
    log.info("Scheduler ML iniciado.")

def _job_retrain():
    log.info("Reentrenamiento ML iniciado…")
    run(["python", "scripts/generate_dataset.py"], check=False)
    run(["python", "scripts/train_model.py"], check=False)
    log.info("Reentrenamiento ML finalizado.")
