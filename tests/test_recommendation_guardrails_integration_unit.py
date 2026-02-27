from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys

import pytest
from fastapi import HTTPException

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.append(str(BASE_DIR))

from backend.routers import apuestas as apuestas_router
from backend.routers import partidos as partidos_router
from backend.routers import system as system_router
from backend.services import apuestas_service
from backend.utils import resolve_operating_day
from backend.services import recommendation_guardrails_metrics


class _FakeAnalisisQuery:
    def filter(self, *args, **kwargs):  # noqa: ANN002, ANN003
        return self

    def order_by(self, *args, **kwargs):  # noqa: ANN002, ANN003
        return self

    def limit(self, _n: int):
        return self

    def all(self):
        return []


class _FakeSession:
    def query(self, *args, **kwargs):  # noqa: ANN002, ANN003
        return _FakeAnalisisQuery()


def test_router_operating_day_rejections_increment_guardrail_counter() -> None:
    recommendation_guardrails_metrics.reset()

    yesterday = (datetime.now(timezone.utc) - timedelta(days=1)).date()
    with pytest.raises(HTTPException):
        resolve_operating_day(yesterday)

    with pytest.raises(HTTPException):
        resolve_operating_day(
            yesterday,
            now_utc=datetime.now(timezone.utc),
        )

    snapshot = recommendation_guardrails_metrics.snapshot()
    assert snapshot["router_reject_fecha_operativa_distinta_hoy"] >= 2


def test_apuestas_service_counts_no_recent_analysis_guardrail() -> None:
    recommendation_guardrails_metrics.reset()

    out = apuestas_service._generar_recomendaciones_desde_analisis(
        db=_FakeSession(),
        cantidad=2,
        min_probabilidad_modelo=0.5,
    )
    assert out == []

    snapshot = recommendation_guardrails_metrics.snapshot()
    assert snapshot["service_skip_no_recent_analysis"] >= 1


def test_system_guardrails_metrics_endpoint_returns_snapshot() -> None:
    recommendation_guardrails_metrics.reset()
    recommendation_guardrails_metrics.increment("router_reject_estricto_hoy_false", 3)

    out = system_router.recommendation_guardrails_metrics_endpoint(_=None)
    assert isinstance(out, dict)
    assert "counters" in out
    assert isinstance(out["counters"], dict)
    assert out["counters"].get("router_reject_estricto_hoy_false", 0) >= 3
    assert isinstance(out.get("timestamp"), str)
