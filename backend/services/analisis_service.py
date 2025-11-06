"""Service helpers for Analisis persistence."""
from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

from backend import models


def _extraer_probabilidades(resultado: dict) -> tuple[Optional[float], Optional[float], Optional[float]]:
    prediccion = resultado.get("prediccion") or {}

    prob_local = resultado.get("probabilidad_local")
    if prob_local is None:
        prob_local = prediccion.get("win_prob_local")

    prob_empate = resultado.get("probabilidad_empate")
    if prob_empate is None:
        prob_empate = prediccion.get("draw_prob")

    prob_visitante = resultado.get("probabilidad_visitante")
    if prob_visitante is None:
        prob_visitante = prediccion.get("win_prob_visitante")

    return prob_local, prob_empate, prob_visitante


def _extraer_recomendacion(resultado: dict) -> Optional[str]:
    prediccion = resultado.get("prediccion") or {}
    return resultado.get("recomendacion") or prediccion.get("recomendacion")


def _extraer_kelly(resultado: dict) -> Optional[float]:
    if "kelly_stake" in resultado and resultado["kelly_stake"] is not None:
        return resultado["kelly_stake"]

    kelly = resultado.get("kelly") or {}
    stake = kelly.get("apuesta_sugerida")
    if stake is None:
        stake = kelly.get("stake")
    return stake


def guardar_analisis_en_db(
    db: Session,
    resultado: dict,
    partido: Optional[models.Partido] = None,
) -> models.Analisis:
    """Persiste un análisis usando SQLAlchemy."""

    prob_local, prob_empate, prob_visitante = _extraer_probabilidades(resultado)
    recomendacion = _extraer_recomendacion(resultado)
    kelly_stake = _extraer_kelly(resultado)

    analisis = models.Analisis(
        partido_id=partido.id if partido else None,
        probabilidad_local=prob_local,
        probabilidad_empate=prob_empate,
        probabilidad_visitante=prob_visitante,
        recomendacion=recomendacion,
        kelly_stake=kelly_stake,
    )

    db.add(analisis)
    db.commit()
    db.refresh(analisis)
    return analisis
