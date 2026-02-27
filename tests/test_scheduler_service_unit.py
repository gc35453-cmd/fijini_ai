import sys
from pathlib import Path
from datetime import datetime, timedelta

import pytest

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.append(str(BASE_DIR))

from backend.services import scheduler_service  # backend/services/scheduler_service.py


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
    Si SCHEDULER_ENABLED == 'true', start_scheduler debe crear un BackgroundScheduler
    y marcarlo como iniciado. stop_scheduler debe apagarlo.
    """

    monkeypatch.setenv("SCHEDULER_ENABLED", "true")
    monkeypatch.setenv("ML_SCHEDULER_ENABLED", "false")
    monkeypatch.setattr(scheduler_service, "_scheduler", None, raising=False)
    monkeypatch.setattr(scheduler_service, "BackgroundScheduler", DummyScheduler, raising=False)

    scheduler_service.start_scheduler()

    # Debe haberse creado una instancia DummyScheduler
    assert isinstance(scheduler_service._scheduler, DummyScheduler)
    sched = scheduler_service._scheduler

    # No debe tener jobs (reentrenamiento fue eliminado)
    assert len(sched.jobs) == 0

    assert sched.started is True

    # Ahora probamos stop_scheduler
    scheduler_service.stop_scheduler()
    assert scheduler_service._scheduler is None
    assert sched.shutdown_called is True
