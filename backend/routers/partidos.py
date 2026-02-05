# backend/routers/partidos.py
from __future__ import annotations

from datetime import datetime
from typing import Dict

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.ai_engine import analizar_partido_real
from backend.database import get_db
from backend.deps.auth import get_current_user
from backend.models import Partido
from backend.schemas import (
    PartidoAnalisisRequest,
    PartidoAnalisisResponse,
    PartidoPrediccion,
    PartidoStats,
)
from backend.services.analisis_service import guardar_analisis_en_db
from backend.services.feature_builder import features_from_stats

router = APIRouter(
    prefix="/partidos",
    tags=["Partidos"],
    dependencies=[Depends(get_current_user)],
)

def _stats_default() -> Dict[str, float]:
    return {
        "liga_id": 1.0,
        "goles_promedio": 1.0,
        "goles_contra_promedio": 1.0,
        "posesion": 50.0,
        "win_rate": 0.5,
        "tiros_promedio": 8.0,
        "form_factor": 0.5,
        "amarillas": 0.0,
    }


def _as_float(value: object, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return float(default)


@router.post("/analizar", response_model=PartidoAnalisisResponse)
def analizar_partido_endpoint(data: PartidoAnalisisRequest, db: Session = Depends(get_db)) -> PartidoAnalisisResponse:
    """
    Analiza un partido entre dos equipos usando el modelo de IA real (XGBoost).
    Si el modelo no está disponible, usa el simulador como fallback.
    Guarda automáticamente el resultado en la base de datos.
    """
    try:
        partido = (
            db.query(Partido)
            .filter(Partido.equipo_local == data.equipo_local)
            .filter(Partido.equipo_visitante == data.equipo_visitante)
            .first()
        )

        stats_local = _stats_default()
        stats_visitante = _stats_default()

        if partido:
            stats_local.update(partido.stats_local_dict)
            stats_visitante.update(partido.stats_visitante_dict)
        elif data.stats_local or data.stats_visitante:
            stats_local.update(data.stats_local or {})
            stats_visitante.update(data.stats_visitante or {})

        features = features_from_stats(stats_local, stats_visitante)

        contexto = {
            "equipo_local": data.equipo_local,
            "equipo_visitante": data.equipo_visitante,
            "stats_local": stats_local,
            "stats_visitante": stats_visitante,
            "timestamp": datetime.utcnow(),
        }

        resultado = analizar_partido_real(features, contexto=contexto)

        guardar_analisis_en_db(
            db,
            equipo_local=data.equipo_local,
            equipo_visitante=data.equipo_visitante,
            resultado=resultado,
            partido=partido,
        )

        timestamp = resultado.get("timestamp")
        if isinstance(timestamp, str):
            timestamp_dt = datetime.fromisoformat(timestamp)
        elif isinstance(timestamp, datetime):
            timestamp_dt = timestamp
        else:
            timestamp_dt = datetime.utcnow()

        prediccion = resultado.get("prediccion", {})

        stats_local_out = {
            "goles_promedio": _as_float(stats_local.get("goles_promedio", 0.0)),
            "goles_contra_promedio": _as_float(stats_local.get("goles_contra_promedio", 0.0)),
            "posesion": _as_float(stats_local.get("posesion", 50.0)),
            "win_rate": _as_float(stats_local.get("win_rate", 0.0)),
            "tiros_promedio": _as_float(stats_local.get("tiros_promedio", 0.0)),
            "form_factor": _as_float(stats_local.get("form_factor", 0.0)),
        }

        stats_visitante_out = {
            "goles_promedio": _as_float(stats_visitante.get("goles_promedio", 0.0)),
            "goles_contra_promedio": _as_float(stats_visitante.get("goles_contra_promedio", 0.0)),
            "posesion": _as_float(stats_visitante.get("posesion", 50.0)),
            "win_rate": _as_float(stats_visitante.get("win_rate", 0.0)),
            "tiros_promedio": _as_float(stats_visitante.get("tiros_promedio", 0.0)),
            "form_factor": _as_float(stats_visitante.get("form_factor", 0.0)),
        }

        return PartidoAnalisisResponse(
            equipo_local=data.equipo_local,
            equipo_visitante=data.equipo_visitante,
            prediccion=PartidoPrediccion(
                win_prob_local=_as_float(prediccion.get("win_prob_local", 0.0)),
                draw_prob=_as_float(prediccion.get("draw_prob", 0.0)),
                win_prob_visitante=_as_float(prediccion.get("win_prob_visitante", 0.0)),
            ),
            confianza=_as_float(resultado.get("confianza", 0.0)),
            stats_local=stats_local_out,
            stats_visitante=stats_visitante_out,
            kelly=resultado.get("kelly", {}),
            timestamp=timestamp_dt,
        )

    except FileNotFoundError:
        raise HTTPException(
            status_code=500,
            detail="El modelo IA no se encontró. Ejecutá 'python scripts/train_model.py' antes de analizar."
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=f"Error en datos del partido: {e}")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error interno en el análisis: {e}")
