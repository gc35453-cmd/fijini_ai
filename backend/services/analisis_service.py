"""Servicios relacionados con el historial de análisis IA."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Optional
import logging

from sqlalchemy.orm import Session

from backend import models


def guardar_analisis_en_db(
    db: Session,
    equipo_local: str,
    equipo_visitante: str,
    resultado: dict,
    partido: Optional[models.Partido] = None,
) -> models.AnalisisIA:
    """Persiste un resultado de análisis IA utilizando SQLAlchemy."""

    prediccion = resultado.get("prediccion", {})
    stats_local = resultado.get("stats_local") or {}
    stats_visitante = resultado.get("stats_visitante") or {}
    kelly = resultado.get("kelly") or {}

    timestamp_value = resultado.get("timestamp")
    if isinstance(timestamp_value, str):
        try:
            timestamp_dt = datetime.fromisoformat(timestamp_value)
        except ValueError:
            timestamp_dt = datetime.now(timezone.utc)
    elif isinstance(timestamp_value, datetime):
        timestamp_dt = timestamp_value
    else:
        timestamp_dt = datetime.now(timezone.utc)

    analisis = models.AnalisisIA(
        partido_id=partido.id if partido else None,
        equipo_local=equipo_local,
        equipo_visitante=equipo_visitante,
        probabilidad_local=float(prediccion.get("win_prob_local", 0.0)),
        probabilidad_empate=float(prediccion.get("draw_prob", prediccion.get("probabilidad_empate", 0.0))),
        probabilidad_visitante=float(prediccion.get("win_prob_visitante", 0.0)),
        confianza=float(resultado.get("confianza", 0.0)),
        kelly_stake=float(
            kelly.get("apuesta_sugerida")
            or kelly.get("amount")
            or 0.0
        ),
        recomendacion=kelly.get("recomendacion") or prediccion.get("recomendacion"),
        stats_local=json.dumps(stats_local),
        stats_visitante=json.dumps(stats_visitante),
        kelly_json=json.dumps(kelly),
        fecha_analisis=timestamp_dt,
    )

    db.add(analisis)
    try:
        db.commit()
        db.refresh(analisis)
        return analisis
    except Exception as exc:  # noqa: BLE001
        # Importante: dejar la sesión limpia para que el request no quede "poisoned"
        db.rollback()

        # Devolver el objeto en memoria (no persistido) para no romper el flujo de análisis.
        # Nota: analisis.id será None si no se persistió.
        # También dejamos trazabilidad mínima en logs.
        logging.getLogger(__name__).exception("Fallo al persistir AnalisisIA: %s", exc)

        return analisis
