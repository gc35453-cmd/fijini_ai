# backend/routers/partidos.py
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List
import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from backend.ai_engine import analizar_partido_real
from backend.database import get_db
from backend.deps.auth import get_current_user
from backend.models import AnalisisIA, Partido
from backend.schemas import (
    ApuestasRecomendadasCategorizadas,
    PartidoAnalisisRequest,
    PartidoAnalisisResponse,
    PartidoResponse,
    PartidoPrediccion,
)
from backend.services import apuestas_service, partido_context_service, partidos_sync_service
from backend.services.analisis_service import guardar_analisis_en_db
from backend.services.feature_builder import features_from_stats
from backend.utils import safe_float

router = APIRouter(
    prefix="/partidos",
    tags=["Partidos"],
    dependencies=[Depends(get_current_user)],
)
logger = logging.getLogger(__name__)


def _partido_to_response(partido: Partido) -> Dict[str, Any]:
    return {
        "id": partido.id,
        "match_id": partido.match_id,
        "equipo_local": partido.equipo_local,
        "equipo_visitante": partido.equipo_visitante,
        "liga": partido.liga,
        "fecha": partido.fecha,
        "stats_local": partido.stats_local_dict,
        "stats_visitante": partido.stats_visitante_dict,
    }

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


def _to_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _ensure_recent_analysis_for_partido(
    db: Session,
    partido: Partido,
    max_age_minutes: int,
) -> Dict[str, Any]:
    latest = (
        db.query(AnalisisIA)
        .filter(AnalisisIA.partido_id == partido.id)
        .order_by(AnalisisIA.fecha_analisis.desc())
        .first()
    )

    now_utc = datetime.now(timezone.utc)
    if latest and latest.fecha_analisis:
        age = now_utc - _to_utc(latest.fecha_analisis)
        if age <= timedelta(minutes=int(max_age_minutes)):
            return {
                "generated": False,
                "analisis_id": latest.id,
                "age_minutes": int(age.total_seconds() // 60),
            }

    stats_local = _stats_default()
    stats_visitante = _stats_default()
    stats_local.update(partido.stats_local_dict)
    stats_visitante.update(partido.stats_visitante_dict)

    features = features_from_stats(stats_local, stats_visitante)
    contexto = {
        "equipo_local": partido.equipo_local,
        "equipo_visitante": partido.equipo_visitante,
        "stats_local": stats_local,
        "stats_visitante": stats_visitante,
        "timestamp": now_utc,
    }
    resultado = analizar_partido_real(features, contexto=contexto)
    saved = guardar_analisis_en_db(
        db,
        equipo_local=partido.equipo_local,
        equipo_visitante=partido.equipo_visitante,
        resultado=resultado,
        partido=partido,
    )
    return {
        "generated": True,
        "analisis_id": getattr(saved, "id", None),
        "age_minutes": 0,
    }


@router.get("", response_model=List[PartidoResponse])
def listar_partidos_endpoint(
    liga: str | None = Query(
        None,
        description="Filtro opcional por liga (coincidencia parcial, case-insensitive).",
    ),
    limit: int = Query(200, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    requested_bundesliga = bool(liga and "bundesliga" in liga.strip().lower())
    if requested_bundesliga:
        try:
            sync_summary = partidos_sync_service.sync_bundesliga_fixtures_to_partidos(db=db)
            logger.info(
                "Bundesliga sync before /partidos: fixtures_seen=%s inserted=%s updated=%s skipped=%s",
                sync_summary.get("fixtures_seen", 0),
                sync_summary.get("inserted", 0),
                sync_summary.get("updated", 0),
                sync_summary.get("skipped", 0),
            )
        except Exception:
            logger.exception("Failed syncing Bundesliga fixtures into partidos")

    query = db.query(Partido)
    if liga is not None and liga.strip():
        query = query.filter(Partido.liga.ilike(f"%{liga.strip()}%"))

    partidos = (
        query
        .order_by(Partido.id.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    return [_partido_to_response(p) for p in partidos]


@router.get("/ligas", response_model=List[str])
def listar_ligas_disponibles_endpoint(db: Session = Depends(get_db)):
    rows = (
        db.query(Partido.liga)
        .filter(Partido.liga.isnot(None))
        .distinct()
        .order_by(Partido.liga.asc())
        .all()
    )
    ligas = [row[0] for row in rows if isinstance(row[0], str) and row[0].strip()]
    if partidos_sync_service.has_bundesliga_fixtures_results(db=db):
        if not any("bundesliga" in liga.strip().lower() for liga in ligas):
            ligas.insert(0, partidos_sync_service.BUNDESLIGA_LABEL)
    return ligas


@router.get("/{partido_id}/recomendaciones", response_model=ApuestasRecomendadasCategorizadas)
def recomendar_partido_endpoint(
    partido_id: int,
    cantidad: int = Query(10, ge=1, le=50),
    min_probabilidad: float = Query(0.4, ge=0.0, le=1.0),
    auto_preparar: bool = Query(
        True,
        description=(
            "Si true, completa stats faltantes y genera/reutiliza analisis reciente "
            "antes de calcular recomendaciones."
        ),
    ),
    lookback_partidos: int = Query(8, ge=3, le=20),
    max_edad_analisis_min: int = Query(240, ge=5, le=1440),
    db: Session = Depends(get_db),
):
    partido = db.query(Partido).filter(Partido.id == partido_id).first()
    if not partido:
        raise HTTPException(status_code=404, detail="Partido no encontrado")

    if auto_preparar:
        try:
            stats_summary = partido_context_service.ensure_partido_stats(
                db=db,
                partido=partido,
                lookback=lookback_partidos,
            )
            logger.info(
                "partido_id=%s stats_ready updated=%s source=%s local_complete=%s away_complete=%s",
                partido.id,
                stats_summary.get("updated"),
                stats_summary.get("source"),
                stats_summary.get("local_complete"),
                stats_summary.get("away_complete"),
            )
        except Exception:
            logger.exception("Failed auto-preparing stats for partido_id=%s", partido.id)

        try:
            analysis_summary = _ensure_recent_analysis_for_partido(
                db=db,
                partido=partido,
                max_age_minutes=max_edad_analisis_min,
            )
            logger.info(
                "partido_id=%s analysis_ready generated=%s analisis_id=%s age_minutes=%s",
                partido.id,
                analysis_summary.get("generated"),
                analysis_summary.get("analisis_id"),
                analysis_summary.get("age_minutes"),
            )
        except Exception:
            logger.exception("Failed auto-preparing analysis for partido_id=%s", partido.id)

    return apuestas_service.obtener_recomendaciones_categorizadas(
        cantidad=cantidad,
        min_probabilidad=min_probabilidad,
        db=db,
        partido_id=partido.id,
        allow_simulated=False,
    )


@router.get("/{partido_id}", response_model=PartidoResponse)
def obtener_partido_endpoint(partido_id: int, db: Session = Depends(get_db)):
    partido = db.query(Partido).filter(Partido.id == partido_id).first()
    if not partido:
        raise HTTPException(status_code=404, detail="Partido no encontrado")
    return _partido_to_response(partido)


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
            "timestamp": datetime.now(timezone.utc),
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
            timestamp_dt = datetime.now(timezone.utc)

        prediccion = resultado.get("prediccion", {})

        stats_local_out = {
            "goles_promedio": safe_float(stats_local.get("goles_promedio", 0.0)),
            "goles_contra_promedio": safe_float(stats_local.get("goles_contra_promedio", 0.0)),
            "posesion": safe_float(stats_local.get("posesion", 50.0)),
            "win_rate": safe_float(stats_local.get("win_rate", 0.0)),
            "tiros_promedio": safe_float(stats_local.get("tiros_promedio", 0.0)),
            "form_factor": safe_float(stats_local.get("form_factor", 0.0)),
        }

        stats_visitante_out = {
            "goles_promedio": safe_float(stats_visitante.get("goles_promedio", 0.0)),
            "goles_contra_promedio": safe_float(stats_visitante.get("goles_contra_promedio", 0.0)),
            "posesion": safe_float(stats_visitante.get("posesion", 50.0)),
            "win_rate": safe_float(stats_visitante.get("win_rate", 0.0)),
            "tiros_promedio": safe_float(stats_visitante.get("tiros_promedio", 0.0)),
            "form_factor": safe_float(stats_visitante.get("form_factor", 0.0)),
        }

        return PartidoAnalisisResponse(
            equipo_local=data.equipo_local,
            equipo_visitante=data.equipo_visitante,
            prediccion=PartidoPrediccion(
                win_prob_local=safe_float(prediccion.get("win_prob_local", 0.0)),
                draw_prob=safe_float(prediccion.get("draw_prob", 0.0)),
                win_prob_visitante=safe_float(prediccion.get("win_prob_visitante", 0.0)),
            ),
            confianza=safe_float(resultado.get("confianza", 0.0)),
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
    except ValueError as exc:
        logger.warning("Error de validación en analizar_partido_endpoint: %s", exc)
        raise HTTPException(status_code=400, detail="Error en datos del partido.")
    except Exception as exc:
        logger.exception("Error interno en analizar_partido_endpoint")
        raise HTTPException(status_code=500, detail="Error interno en el análisis.")
