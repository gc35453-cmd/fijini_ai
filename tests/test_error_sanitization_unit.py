from pathlib import Path
import sys

import pytest
from fastapi import HTTPException

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.append(str(BASE_DIR))

from backend import main  # noqa: E402
from backend.routers import partidos  # noqa: E402
from backend.schemas import PartidoAnalisisRequest  # noqa: E402


class _DummyQuery:
    def filter(self, *args, **kwargs):
        return self

    def first(self):
        return None


class _DummyDb:
    def query(self, *args, **kwargs):
        return _DummyQuery()


def test_partidos_endpoint_hides_value_error_details(monkeypatch):
    def _raise_value_error(*args, **kwargs):
        raise ValueError("sensitive input detail")

    monkeypatch.setattr(partidos, "features_from_stats", _raise_value_error)

    payload = PartidoAnalisisRequest(equipo_local="Team A", equipo_visitante="Team B")
    with pytest.raises(HTTPException) as exc_info:
        partidos.analizar_partido_endpoint(payload, db=_DummyDb())

    assert exc_info.value.status_code == 400
    assert exc_info.value.detail == "Error en datos del partido."


def test_partidos_endpoint_hides_unexpected_error_details(monkeypatch):
    def _ok_features(*args, **kwargs):
        return {}

    def _raise_runtime_error(*args, **kwargs):
        raise RuntimeError("sensitive internal detail")

    monkeypatch.setattr(partidos, "features_from_stats", _ok_features)
    monkeypatch.setattr(partidos, "analizar_partido_real", _raise_runtime_error)

    payload = PartidoAnalisisRequest(equipo_local="Team A", equipo_visitante="Team B")
    with pytest.raises(HTTPException) as exc_info:
        partidos.analizar_partido_endpoint(payload, db=_DummyDb())

    assert exc_info.value.status_code == 500
    assert exc_info.value.detail == "Error interno en el análisis."


def test_main_health_check_hides_database_exception_details(monkeypatch):
    class _BrokenSessionContext:
        def __enter__(self):
            raise RuntimeError("sensitive db error")

        def __exit__(self, exc_type, exc, tb):
            return False

    monkeypatch.setattr(main.database, "SessionLocal", lambda: _BrokenSessionContext())

    payload = main.health_check()
    assert payload["status"] == "degraded"
    assert payload["database"] == "error"
