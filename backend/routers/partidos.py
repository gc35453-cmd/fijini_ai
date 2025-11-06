"""Routers relacionados con análisis de partidos."""
from __future__ import annotations

import json
from datetime import datetime
from json import JSONDecodeError
from typing import Dict, Tuple

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.models import Partido
from backend.schemas import (
    PartidoAnalisisRequest,
    PartidoAnalisisResponse,
    PartidoStats,
    PartidoPrediccion,
)
from backend.ai_engine import analizar_partido_real
from backend.services.analisis_service import guardar_analisis_en_db
from backend.services.feature_builder import features_from_stats

router = APIRouter(prefix="/partidos", tags=["Partidos"])

DEFAULT_LOCAL_STATS: Dict[str, float] = {
    "goles_promedio": 1.8,
    "goles_contra_promedio": 1.1,
    "posesion": 57.0,
    "win_rate": 0.68,
    "tiros_promedio": 10.4,
    "form_factor": 0.83,
    "amarillas": 1.2,
}

DEFAULT_VISITANTE_STATS: Dict[str, float] = {
    "goles_promedio": 1.2,
    "goles_contra_promedio": 1.5,
    "posesion": 43.0,
    "win_rate": 0.45,
    "tiros_promedio": 8.1,
    "form_factor": 0.64,
    "amarillas": 1.0,
}


def _float_value(value, default: float) -> float:
    if value is None:
        return default
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        cleaned = value.strip().replace("%", "")
        try:
            return float(cleaned)
        except ValueError:
            return default
    return default


def _rate_value(value, default: float) -> float:
    val = _float_value(value, default)
    if val > 1:
        return val / 100.0
    return val


def _load_stats(raw: str, fallback: Dict[str, float]) -> Dict[str, float]:
    if not raw:
        return dict(fallback)
    try:
        data = json.loads(raw)
        if isinstance(data, dict):
            merged = dict(fallback)
            merged.update({k: v for k, v in data.items() if v is not None})
            return merged
    except (TypeError, JSONDecodeError):
        pass
    return dict(fallback)


def _stats_for_response(
    raw_stats: Dict[str, float],
    fallback: Dict[str, float],
    opponent: Dict[str, float],
) -> PartidoStats:
    return PartidoStats(
        goles_promedio=_float_value(
            raw_stats.get("goles_promedio"), fallback["goles_promedio"]
        ),
        goles_contra_promedio=_float_value(
            raw_stats.get("goles_contra_promedio"), opponent["goles_promedio"]
        ),
        posesion=_float_value(
            raw_stats.get("posesion") or raw_stats.get("ball_possession"),
            fallback["posesion"],
        ),
        win_rate=_rate_value(raw_stats.get("win_rate"), fallback["win_rate"]),
        tiros_promedio=_float_value(
            raw_stats.get("tiros_promedio") or raw_stats.get("shots_on_goal"),
            fallback["tiros_promedio"],
        ),
        form_factor=_rate_value(
            raw_stats.get("form_factor"), fallback["form_factor"]
        ),
    )


def _amarillas(raw_stats: Dict[str, float]) -> float:
    if "amarillas" in raw_stats:
        return _float_value(raw_stats["amarillas"], 0.0)
    if "amarillas_promedio" in raw_stats:
        return _float_value(raw_stats["amarillas_promedio"], 0.0)
    if "yellow_cards" in raw_stats:
        return _float_value(raw_stats["yellow_cards"], 0.0)
    return 0.0


def _build_features(
    local_stats: PartidoStats,
    visitante_stats: PartidoStats,
    raw_local: Dict[str, float],
    raw_visitante: Dict[str, float],
    liga: str | None,
) -> Dict[str, float]:
    combined = {
        "goles_local": local_stats.goles_promedio,
        "goles_visitante": visitante_stats.goles_promedio,
        "tiros_local": local_stats.tiros_promedio,
        "tiros_visitante": visitante_stats.tiros_promedio,
        "posesion_local": local_stats.posesion,
        "posesion_visitante": visitante_stats.posesion,
        "amarillas_local": _amarillas(raw_local),
        "amarillas_visitante": _amarillas(raw_visitante),
    }

    liga_valor = 0.0
    if liga:
        try:
            liga_valor = float(liga)
        except ValueError:
            liga_valor = 0.0
    combined["liga"] = liga_valor
    return combined


def _ensure_partido(
    db: Session,
    data: PartidoAnalisisRequest,
    stats_local_raw: Dict[str, float],
    stats_visitante_raw: Dict[str, float],
    partido_existente: Partido | None,
) -> Partido:
    if partido_existente is None:
        partido = Partido(
            equipo_local=data.equipo_local,
            equipo_visitante=data.equipo_visitante,
            liga=data.liga,
            fecha=data.fecha or datetime.utcnow(),
            stats_local=json.dumps(stats_local_raw),
            stats_visitante=json.dumps(stats_visitante_raw),
        )
        db.add(partido)
    else:
        partido = partido_existente
        partido.liga = data.liga or partido.liga
        if data.fecha:
            partido.fecha = data.fecha
        partido.stats_local = json.dumps(stats_local_raw)
        partido.stats_visitante = json.dumps(stats_visitante_raw)
        db.add(partido)

    db.flush()
    return partido


def _prediccion_para_respuesta(resultado: dict) -> Tuple[PartidoPrediccion, float]:
    prediccion_data = resultado.get("prediccion") or {}
    prob_local = resultado.get("probabilidad_local")
    prob_empate = resultado.get("probabilidad_empate")
    prob_visitante = resultado.get("probabilidad_visitante")

    if prob_local is None:
        prob_local = prediccion_data.get("win_prob_local")
    if prob_empate is None:
        prob_empate = prediccion_data.get("draw_prob")
    if prob_visitante is None:
        prob_visitante = prediccion_data.get("win_prob_visitante")

    prediccion = PartidoPrediccion(
        win_prob_local=prob_local or 0.0,
        draw_prob=prob_empate or 0.0,
        win_prob_visitante=prob_visitante or 0.0,
    )

    confianza = resultado.get("confianza")
    if confianza is None:
        confianza = max(
            [p for p in [prob_local, prob_empate, prob_visitante] if p is not None],
            default=0.0,
        )

    return prediccion, confianza


@router.post("/analizar", response_model=PartidoAnalisisResponse)
def analizar_partido_endpoint(
    data: PartidoAnalisisRequest, db: Session = Depends(get_db)
):
    try:
        partido = (
            db.query(Partido)
            .filter(Partido.equipo_local == data.equipo_local)
            .filter(Partido.equipo_visitante == data.equipo_visitante)
            .first()
        )

        stats_local_raw = _load_stats(
            partido.stats_local if partido else None, DEFAULT_LOCAL_STATS
        )
        stats_visitante_raw = _load_stats(
            partido.stats_visitante if partido else None,
            DEFAULT_VISITANTE_STATS,
        )

        stats_local = _stats_for_response(
            stats_local_raw, DEFAULT_LOCAL_STATS, DEFAULT_VISITANTE_STATS
        )
        stats_visitante = _stats_for_response(
            stats_visitante_raw, DEFAULT_VISITANTE_STATS, DEFAULT_LOCAL_STATS
        )

        combined_stats = _build_features(
            stats_local,
            stats_visitante,
            stats_local_raw,
            stats_visitante_raw,
            data.liga or (partido.liga if partido else None),
        )

        features = features_from_stats(combined_stats)
        features.update(
            {
                "equipo_local": data.equipo_local,
                "equipo_visitante": data.equipo_visitante,
            }
        )

        resultado = analizar_partido_real(features)

        partido = _ensure_partido(
            db, data, stats_local_raw, stats_visitante_raw, partido
        )

        analisis_guardado = guardar_analisis_en_db(
            db, resultado, partido
        )

        prediccion, confianza = _prediccion_para_respuesta(resultado)

        kelly = resultado.get("kelly") or {}
        if analisis_guardado.kelly_stake is not None:
            kelly.setdefault("apuesta_sugerida", analisis_guardado.kelly_stake)

        return {
            "equipo_local": data.equipo_local,
            "equipo_visitante": data.equipo_visitante,
            "prediccion": prediccion,
            "confianza": confianza,
            "stats_local": stats_local,
            "stats_visitante": stats_visitante,
            "kelly": kelly,
            "timestamp": datetime.now(),
        }

    except FileNotFoundError:
        raise HTTPException(
            status_code=500,
            detail="El modelo IA no se encontró. Ejecutá 'python scripts/train_model.py' antes de analizar.",
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=400, detail=f"Error en datos del partido: {exc}"
        ) from exc
    except Exception as exc:  # pragma: no cover - fallback
        raise HTTPException(
            status_code=500, detail=f"Error interno en el análisis: {exc}"
        ) from exc
