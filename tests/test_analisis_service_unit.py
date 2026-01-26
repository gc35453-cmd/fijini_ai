from pathlib import Path
import sys
from datetime import datetime

import pytest

# Asegurar que la raíz del proyecto esté en sys.path
BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.append(str(BASE_DIR))

from backend.services.analisis_service import guardar_analisis_en_db  # noqa: E402
from backend import models  # noqa: E402


class FakeSession:
    def __init__(self, fail_commit: bool = False):
        self.fail_commit = fail_commit
        self.add_called = False
        self.commit_called = False
        self.refresh_called = False
        self.rollback_called = False

    def add(self, _obj):
        self.add_called = True

    def commit(self):
        self.commit_called = True
        if self.fail_commit:
            raise RuntimeError("DB commit failed (simulado)")

    def refresh(self, _obj):
        self.refresh_called = True

    def rollback(self):
        self.rollback_called = True


def test_guardar_analisis_en_db_si_falla_commit_no_rompe_y_hace_rollback():
    db = FakeSession(fail_commit=True)

    resultado = {
        "prediccion": {"win_prob_local": 0.6, "draw_prob": 0.2, "win_prob_visitante": 0.2},
        "confianza": 0.85,
        "kelly": {"apuesta_sugerida": 0.1, "recomendacion": "Victoria local"},
        "stats_local": {"goles_promedio": 2.0},
        "stats_visitante": {"goles_promedio": 1.2},
        "timestamp": datetime(2025, 1, 1, 12, 0, 0),
    }

    analisis = guardar_analisis_en_db(
        db=db,
        equipo_local="River",
        equipo_visitante="Boca",
        resultado=resultado,
        partido=None,
    )

    # No debe reventar y debe devolver el objeto (no persistido)
    assert isinstance(analisis, models.AnalisisIA)

    # Debe haber intentado persistir y luego limpiar la sesión
    assert db.add_called is True
    assert db.commit_called is True
    assert db.rollback_called is True

    # refresh no debe llamarse si commit falla
    assert db.refresh_called is False


def test_guardar_analisis_en_db_ok_commit_y_refresh():
    db = FakeSession(fail_commit=False)

    resultado = {
        "prediccion": {"win_prob_local": 0.6, "draw_prob": 0.2, "win_prob_visitante": 0.2},
        "confianza": 0.85,
        "kelly": {"apuesta_sugerida": 0.1, "recomendacion": "Victoria local"},
        "stats_local": {"goles_promedio": 2.0},
        "stats_visitante": {"goles_promedio": 1.2},
        "timestamp": "2025-01-01T12:00:00",
    }

    analisis = guardar_analisis_en_db(
        db=db,
        equipo_local="River",
        equipo_visitante="Boca",
        resultado=resultado,
        partido=None,
    )

    assert isinstance(analisis, models.AnalisisIA)
    assert db.add_called is True
    assert db.commit_called is True
    assert db.refresh_called is True
    assert db.rollback_called is False
