from pathlib import Path
import sys

import pytest
from fastapi import HTTPException

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.append(str(BASE_DIR))

from backend import main  # noqa: E402
from backend.routers import partidos, system  # noqa: E402
from backend.schemas import PartidoAnalisisRequest  # noqa: E402


class _DummyQuery:
    def filter(self, *args, **kwargs):
        return self

    def first(self):
        return None


class _DummyDb:
    def query(self, *args, **kwargs):
        return _DummyQuery()


def test_partidos_endpoint_rejects_unknown_partido():
    """When no partido is found by team name, return 422 (not leak internals)."""
    payload = PartidoAnalisisRequest(equipo_local="Team A", equipo_visitante="Team B")
    with pytest.raises(HTTPException) as exc_info:
        partidos.analizar_partido_endpoint(payload, db=_DummyDb())

    assert exc_info.value.status_code == 422
    assert "fixture mapping" in exc_info.value.detail.lower()


def test_partidos_endpoint_hides_unexpected_error_details(monkeypatch):
    """Internal errors should return generic 500, not leak details."""

    class _FakePartido:
        id = 1
        match_id = "12345"
        equipo_local = "Team A"
        equipo_visitante = "Team B"
        stats_local_dict = {}
        stats_visitante_dict = {}

    class _PartidoQuery:
        def filter(self, *a, **kw):
            return self

        def first(self):
            return _FakePartido()

    class _DbWithPartido:
        def query(self, *a, **kw):
            return _PartidoQuery()

    def _raise_runtime_error(*args, **kwargs):
        raise RuntimeError("sensitive internal detail")

    monkeypatch.setattr(partidos, "_run_model_all_markets", _raise_runtime_error)

    payload = PartidoAnalisisRequest(equipo_local="Team A", equipo_visitante="Team B")
    with pytest.raises(HTTPException) as exc_info:
        partidos.analizar_partido_endpoint(payload, db=_DbWithPartido())

    assert exc_info.value.status_code == 500
    assert exc_info.value.detail == "Error interno en el análisis."


def test_system_health_check_hides_database_exception_details():
    """The canonical /system/health endpoint returns degraded when the DB query fails."""

    class _BrokenSession:
        def execute(self, *a, **kw):
            raise RuntimeError("sensitive db error")

        def query(self, *a, **kw):
            raise RuntimeError("sensitive db error")

    payload = system.health_check(db=_BrokenSession())
    assert payload["status"] == "degraded"
    assert payload["database"]["status"] == "error"
    # Ensure the raw exception message is not leaked to the caller.
    assert "sensitive" not in str(payload)
