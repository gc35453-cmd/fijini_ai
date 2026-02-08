import sys
from pathlib import Path
from types import SimpleNamespace
from datetime import datetime, timedelta

import pytest

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.append(str(BASE_DIR))

from backend.services import scheduler_service  # backend/services/scheduler_service.py


def test_job_retrain_llama_scripts_generate_y_train(monkeypatch):
    """
    _job_retrain debe llamar a:
    - python scripts/generate_dataset.py
    - python scripts/train_model.py
    (usando sys.executable)
    """

    llamadas = []

    def fake_run(args, check=False, capture_output=False, text=False, timeout=None):
        llamadas.append((tuple(args), check, capture_output, text, timeout))
        return SimpleNamespace(returncode=0, stdout="ok", stderr="")

    monkeypatch.setattr(scheduler_service.subprocess, "run", fake_run, raising=False)

    scheduler_service._job_retrain()

    assert len(llamadas) == 2
    cmd1, check1, cap1, text1, timeout1 = llamadas[0]
    cmd2, check2, cap2, text2, timeout2 = llamadas[1]

    # scripts correctos
    assert cap1 is True and text1 is True
    assert cap2 is True and text2 is True
    assert timeout1 == scheduler_service.SCRIPT_TIMEOUT_SECONDS
    assert timeout2 == scheduler_service.SCRIPT_TIMEOUT_SECONDS
    assert cmd1[-1] == "scripts/generate_dataset.py"
    assert cmd2[-1] == "scripts/train_model.py"


class DummyScheduler:
    def __init__(self):
        self.jobs = []
        self.started = False
        self.shutdown_called = False

    def add_job(self, func, trigger, days, next_run_time):
        self.jobs.append((func, trigger, days, next_run_time))

    def start(self):
        self.started = True

    def shutdown(self):
        self.shutdown_called = True


def test_start_scheduler_no_inicia_si_env_desactivado(monkeypatch):
    """
    Si SCHEDULER_ENABLED != 'true', start_scheduler no debe crear scheduler.
    """

    monkeypatch.setenv("SCHEDULER_ENABLED", "false")
    monkeypatch.setenv("ML_SCHEDULER_ENABLED", "true")
    monkeypatch.setattr(scheduler_service, "_scheduler", None, raising=False)
    # Para asegurar que no reviente al instanciar
    monkeypatch.setattr(scheduler_service, "BackgroundScheduler", DummyScheduler, raising=False)

    scheduler_service.start_scheduler()
    assert scheduler_service._scheduler is None


def test_start_y_stop_scheduler_con_env_activado(monkeypatch):
    """
    Si SCHEDULER_ENABLED == 'true', start_scheduler debe crear un BackgroundScheduler,
    registrar un job y marcarlo como iniciado. stop_scheduler debe apagarlo.
    """

    monkeypatch.setenv("SCHEDULER_ENABLED", "true")
    monkeypatch.setenv("ML_SCHEDULER_ENABLED", "false")
    monkeypatch.setattr(scheduler_service, "_scheduler", None, raising=False)
    monkeypatch.setattr(scheduler_service, "BackgroundScheduler", DummyScheduler, raising=False)

    scheduler_service.start_scheduler()

    # Debe haberse creado una instancia DummyScheduler
    assert isinstance(scheduler_service._scheduler, DummyScheduler)
    sched = scheduler_service._scheduler

    # Debe tener al menos un job programado
    assert len(sched.jobs) == 1
    job_func, trigger, days, next_run_time = sched.jobs[0]
    assert days == scheduler_service.RETRAIN_INTERVAL_DAYS
    assert trigger == "interval"
    assert isinstance(next_run_time, datetime)

    assert sched.started is True

    # Ahora probamos stop_scheduler
    scheduler_service.stop_scheduler()
    assert scheduler_service._scheduler is None
    assert sched.shutdown_called is True
