# backend/routers/partidos.py
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List
import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

import sqlite3

from backend import database as _database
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
from backend.services import (
    apuestas_service,
    partido_context_service,
    partidos_sync_service,
    recommendation_guardrails_metrics,
)
from backend.services.analisis_service import guardar_analisis_en_db
from backend.services.value_report_service import predict_market_probs
from backend.services import match_status_service
from backend.utils import safe_float, _to_utc_datetime, resolve_operating_day, is_missing_fixtures_results_error

router = APIRouter(
    prefix="/partidos",
    tags=["Partidos"],
    dependencies=[Depends(get_current_user)],
)
logger = logging.getLogger(__name__)


def _format_utc_z(value: datetime) -> str:
    return value.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _fetch_fixture_meta_by_match_id(
    db: Session,
    match_ids: List[str | None],
) -> Dict[str, Dict[str, Any]]:
    fixture_ids: List[int] = []
    seen: set[int] = set()
    for match_id in match_ids:
        raw = str(match_id or "").strip()
        if not raw:
            continue
        try:
            fixture_id = int(raw)
        except ValueError:
            continue
        if fixture_id <= 0 or fixture_id in seen:
            continue
        seen.add(fixture_id)
        fixture_ids.append(fixture_id)

    if not fixture_ids:
        return {}

    placeholders = ", ".join([f":fid_{idx}" for idx, _ in enumerate(fixture_ids)])
    params = {f"fid_{idx}": fixture_id for idx, fixture_id in enumerate(fixture_ids)}
    stmt = text(
        f"""
        SELECT fixture_id, kickoff_utc, status, updated_at_utc
        FROM fixtures_results
        WHERE fixture_id IN ({placeholders})
        """
    )

    try:
        rows = db.execute(stmt, params).mappings().all()
    except SQLAlchemyError as exc:
        if is_missing_fixtures_results_error(exc):
            return {}
        raise

    out: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        fixture_id = int(row["fixture_id"])
        out[str(fixture_id)] = {
            "fixture_id": fixture_id,
            "kickoff_utc": row.get("kickoff_utc"),
            "status": row.get("status"),
            "updated_at_utc": row.get("updated_at_utc"),
        }
    return out


def _partido_to_response(
    partido: Partido,
    *,
    fixture_meta: Dict[str, Any] | None = None,
) -> Dict[str, Any]:
    kickoff_dt = _to_utc_datetime((fixture_meta or {}).get("kickoff_utc"))
    if kickoff_dt is None:
        kickoff_dt = _to_utc_datetime(partido.fecha)

    provider_status = match_status_service.normalize_provider_status(
        (fixture_meta or {}).get("status")
    )
    status_category = match_status_service.classify_provider_status(provider_status)

    return {
        "id": partido.id,
        "match_id": partido.match_id,
        "equipo_local": partido.equipo_local,
        "equipo_visitante": partido.equipo_visitante,
        "liga": partido.liga,
        "fecha": kickoff_dt or partido.fecha,
        "stats_local": partido.stats_local_dict,
        "stats_visitante": partido.stats_visitante_dict,
        "kickoff_utc": _format_utc_z(kickoff_dt) if kickoff_dt is not None else None,
        "operating_day_utc": kickoff_dt.date().isoformat() if kickoff_dt is not None else None,
        "provider_status": provider_status,
        "status_category": status_category,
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


def _to_operating_day_utc(value: object) -> date | None:
    dt = _to_utc_datetime(value)
    return dt.date() if dt is not None else None


def _run_model_prediction(fixture_id: int, market_id: int = 1):
    """Run the ML model prediction for a fixture. Separated for testability."""
    with sqlite3.connect(_database.DATABASE_PATH) as conn:
        return predict_market_probs(conn, fixture_id=fixture_id, market_id=market_id)


_MODEL_MARKET_IDS = (1, 5, 8)


def _run_model_all_markets(fixture_id: int) -> dict:
    """Run the ML model for markets 1 (1X2), 5 (O/U 2.5), 8 (BTTS).

    Returns ``{1: {"home": ..., "draw": ..., "away": ...}, 5: {...}, 8: {...}}``.
    Markets that fail are silently omitted.
    """
    results: dict = {}
    for mid in _MODEL_MARKET_IDS:
        probs, err = _run_model_prediction(fixture_id, market_id=mid)
        if probs and not err:
            results[mid] = probs
    return results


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

    if not partido.match_id:
        logger.warning("partido_id=%s has no match_id; cannot run model inference", partido.id)
        return {"generated": False, "analisis_id": None, "reason": "no_fixture_mapping"}

    fixture_id = int(partido.match_id)
    all_markets = _run_model_all_markets(fixture_id)

    probs = all_markets.get(1)
    if not probs:
        logger.warning(
            "Model market-1 prediction failed for partido_id=%s fixture_id=%s",
            partido.id, fixture_id,
        )
        return {"generated": False, "analisis_id": None, "reason": "model_market1_failed"}

    stats_local = _stats_default()
    stats_visitante = _stats_default()
    stats_local.update(partido.stats_local_dict)
    stats_visitante.update(partido.stats_visitante_dict)

    resultado = {
        "prediccion": {
            "win_prob_local": probs.get("home", 0.0),
            "draw_prob": probs.get("draw", 0.0),
            "win_prob_visitante": probs.get("away", 0.0),
        },
        "confianza": max(probs.values()),
        "stats_local": stats_local,
        "stats_visitante": stats_visitante,
        "kelly": {
            "model_markets": {str(k): v for k, v in all_markets.items()},
        },
        "timestamp": now_utc.isoformat(),
    }

    try:
        saved = guardar_analisis_en_db(
            db,
            equipo_local=partido.equipo_local,
            equipo_visitante=partido.equipo_visitante,
            resultado=resultado,
            partido=partido,
        )
        return {
            "generated": True,
            "analisis_id": saved.id,
            "age_minutes": 0,
        }
    except Exception:
        logger.exception("Failed to persist analysis for partido_id=%s", partido.id)
        return {
            "generated": False,
            "analisis_id": None,
            "age_minutes": 0,
        }


@router.get("", response_model=List[PartidoResponse])
def listar_partidos_endpoint(
    liga: str | None = Query(
        None,
        description="Filtro opcional por liga (coincidencia parcial, case-insensitive).",
    ),
    fecha_operativa: date | None = Query(
        None,
        description=(
            "Fecha operativa UTC (YYYY-MM-DD). "
            "Por defecto usa hoy UTC y devuelve solo ese día."
        ),
    ),
    limit: int = Query(200, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    # Sync fixtures from all configured leagues (or requested league) into partidos.
    from backend.league_registry import LEAGUES
    leagues_to_sync = []
    if liga:
        for lid, meta in LEAGUES.items():
            if meta["name"].lower() in liga.strip().lower() or liga.strip().lower() in meta["name"].lower():
                leagues_to_sync.append((lid, meta["name"]))
    else:
        from backend.config import get_pipeline_league_ids
        for lid in get_pipeline_league_ids():
            if lid in LEAGUES:
                leagues_to_sync.append((lid, LEAGUES[lid]["name"]))

    for lid, label in leagues_to_sync:
        try:
            sync_summary = partidos_sync_service.sync_league_fixtures_to_partidos(db=db, league_id=lid, league_label=label)
            logger.info(
                "%s sync before /partidos: fixtures_seen=%s inserted=%s updated=%s skipped=%s",
                label,
                sync_summary.get("fixtures_seen", 0),
                sync_summary.get("inserted", 0),
                sync_summary.get("updated", 0),
                sync_summary.get("skipped", 0),
            )
        except Exception:
            logger.exception("Failed syncing %s fixtures into partidos", label)

    now_utc = datetime.now(timezone.utc)
    operating_day = fecha_operativa or now_utc.date()
    range_start = datetime.combine(operating_day, datetime.min.time())
    range_end = range_start + timedelta(days=1)

    query = (
        db.query(Partido)
        .filter(Partido.fecha.isnot(None))
        .filter(Partido.fecha >= range_start)
        .filter(Partido.fecha < range_end)
    )
    if liga is not None and liga.strip():
        safe_liga = liga.strip().replace("%", r"\%").replace("_", r"\_")
        query = query.filter(Partido.liga.ilike(f"%{safe_liga}%", escape="\\"))

    partidos = (
        query
        .order_by(Partido.fecha.asc(), Partido.id.asc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    fixture_meta_by_match_id = _fetch_fixture_meta_by_match_id(
        db=db,
        match_ids=[p.match_id for p in partidos],
    )

    out: List[Dict[str, Any]] = []
    for partido in partidos:
        fixture_meta = (
            fixture_meta_by_match_id.get(str(partido.match_id).strip())
            if partido.match_id is not None
            else None
        )
        item = _partido_to_response(partido, fixture_meta=fixture_meta)
        if item.get("kickoff_utc") is None:
            recommendation_guardrails_metrics.increment(
                "router_skip_partido_kickoff_missing_or_invalid"
            )
            continue
        if item.get("operating_day_utc") != operating_day.isoformat():
            recommendation_guardrails_metrics.increment(
                "router_skip_partido_fuera_operating_day"
            )
            continue
        out.append(item)
    return out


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
    from backend.league_registry import LEAGUES
    from backend.config import get_pipeline_league_ids
    for lid in get_pipeline_league_ids():
        if lid in LEAGUES:
            label = LEAGUES[lid]["name"]
            if partidos_sync_service.has_fixtures_results_for_league(db=db, league_id=lid):
                if not any(label.lower() in l.lower() for l in ligas):
                    ligas.append(label)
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
    fecha_operativa: date | None = Query(
        None,
        description=(
            "Fecha operativa (UTC) en formato YYYY-MM-DD. "
            "Por defecto usa la fecha actual UTC."
        ),
    ),
    estricto_hoy: bool = Query(
        True,
        description=(
            "Debe permanecer en true. Por hardening, no se permite desactivar "
            "la restricción de mismo día operativo UTC."
        ),
    ),
    db: Session = Depends(get_db),
):
    partido = db.query(Partido).filter(Partido.id == partido_id).first()
    if not partido:
        raise HTTPException(status_code=404, detail="Partido no encontrado")

    if not estricto_hoy:
        recommendation_guardrails_metrics.increment(
            "router_reject_estricto_hoy_false"
        )
        raise HTTPException(
            status_code=422,
            detail="estricto_hoy=false no está permitido en /partidos/{partido_id}/recomendaciones.",
        )

    now_utc = datetime.now(timezone.utc)
    operating_day = resolve_operating_day(fecha_operativa, now_utc=now_utc)
    partido_operating_day = _to_operating_day_utc(partido.fecha)
    if partido_operating_day is None or partido_operating_day != operating_day:
        recommendation_guardrails_metrics.increment(
            "router_skip_partido_fuera_operating_day"
        )
        logger.info(
            "Skipping recommendations for partido_id=%s: partido_day=%s operating_day=%s strict_today=true",
            partido.id,
            partido_operating_day,
            operating_day,
        )
        return {"pro": [], "valor": [], "sonadoras": []}

    partido_kickoff_utc = _to_utc(partido.fecha) if isinstance(partido.fecha, datetime) else None
    if partido_kickoff_utc is None or partido_kickoff_utc < now_utc:
        recommendation_guardrails_metrics.increment(
            "router_skip_partido_kickoff_passed"
        )
        logger.info(
            "Skipping recommendations for partido_id=%s: kickoff_utc=%s now_utc=%s strict_today=true",
            partido.id,
            partido_kickoff_utc,
            now_utc,
        )
        return {"pro": [], "valor": [], "sonadoras": []}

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
        operating_day=operating_day,
        require_real_partido=True,
        min_kickoff_utc=now_utc,
        max_analysis_age_minutes=int(max_edad_analisis_min),
    )


@router.get("/{partido_id}", response_model=PartidoResponse)
def obtener_partido_endpoint(partido_id: int, db: Session = Depends(get_db)):
    partido = db.query(Partido).filter(Partido.id == partido_id).first()
    if not partido:
        raise HTTPException(status_code=404, detail="Partido no encontrado")
    fixture_meta_by_match_id = _fetch_fixture_meta_by_match_id(
        db=db,
        match_ids=[partido.match_id],
    )
    fixture_meta = (
        fixture_meta_by_match_id.get(str(partido.match_id).strip())
        if partido.match_id is not None
        else None
    )
    return _partido_to_response(partido, fixture_meta=fixture_meta)


@router.post("/analizar", response_model=PartidoAnalisisResponse)
def analizar_partido_endpoint(data: PartidoAnalisisRequest, db: Session = Depends(get_db)) -> PartidoAnalisisResponse:
    """
    Analiza un partido entre dos equipos usando el modelo B3 (XGBoost calibrado).
    Requiere que el partido exista en la DB con un match_id válido.
    Guarda automáticamente el resultado en la base de datos.
    """
    try:
        partido = (
            db.query(Partido)
            .filter(Partido.equipo_local == data.equipo_local)
            .filter(Partido.equipo_visitante == data.equipo_visitante)
            .first()
        )

        if not partido or not partido.match_id:
            raise HTTPException(
                status_code=422,
                detail=(
                    "No se encontró un partido con fixture mapping para "
                    f"{data.equipo_local} vs {data.equipo_visitante}. "
                    "El partido debe existir en la DB con match_id asignado."
                ),
            )

        fixture_id = int(partido.match_id)
        all_markets = _run_model_all_markets(fixture_id)

        probs = all_markets.get(1)
        if not probs:
            raise HTTPException(
                status_code=500,
                detail="Error en predicción del modelo: market 1 (1X2) sin probabilidades",
            )

        stats_local = _stats_default()
        stats_visitante = _stats_default()
        stats_local.update(partido.stats_local_dict)
        stats_visitante.update(partido.stats_visitante_dict)

        now_utc = datetime.now(timezone.utc)
        kelly_payload = {
            "model_markets": {str(k): v for k, v in all_markets.items()},
        }
        resultado = {
            "prediccion": {
                "win_prob_local": probs.get("home", 0.0),
                "draw_prob": probs.get("draw", 0.0),
                "win_prob_visitante": probs.get("away", 0.0),
            },
            "confianza": max(probs.values()),
            "stats_local": stats_local,
            "stats_visitante": stats_visitante,
            "kelly": kelly_payload,
            "timestamp": now_utc.isoformat(),
        }

        guardar_analisis_en_db(
            db,
            equipo_local=data.equipo_local,
            equipo_visitante=data.equipo_visitante,
            resultado=resultado,
            partido=partido,
        )

        return PartidoAnalisisResponse(
            equipo_local=data.equipo_local,
            equipo_visitante=data.equipo_visitante,
            prediccion=PartidoPrediccion(
                win_prob_local=safe_float(probs.get("home", 0.0)),
                draw_prob=safe_float(probs.get("draw", 0.0)),
                win_prob_visitante=safe_float(probs.get("away", 0.0)),
            ),
            confianza=safe_float(max(probs.values())),
            stats_local={
                "goles_promedio": safe_float(stats_local.get("goles_promedio", 0.0)),
                "goles_contra_promedio": safe_float(stats_local.get("goles_contra_promedio", 0.0)),
                "posesion": safe_float(stats_local.get("posesion", 50.0)),
                "win_rate": safe_float(stats_local.get("win_rate", 0.0)),
                "tiros_promedio": safe_float(stats_local.get("tiros_promedio", 0.0)),
                "form_factor": safe_float(stats_local.get("form_factor", 0.0)),
            },
            stats_visitante={
                "goles_promedio": safe_float(stats_visitante.get("goles_promedio", 0.0)),
                "goles_contra_promedio": safe_float(stats_visitante.get("goles_contra_promedio", 0.0)),
                "posesion": safe_float(stats_visitante.get("posesion", 50.0)),
                "win_rate": safe_float(stats_visitante.get("win_rate", 0.0)),
                "tiros_promedio": safe_float(stats_visitante.get("tiros_promedio", 0.0)),
                "form_factor": safe_float(stats_visitante.get("form_factor", 0.0)),
            },
            kelly={},
            timestamp=now_utc,
        )

    except HTTPException:
        raise
    except ValueError as exc:
        logger.warning("Error de validación en analizar_partido_endpoint: %s", exc)
        raise HTTPException(status_code=400, detail="Error en datos del partido.")
    except Exception as exc:
        logger.exception("Error interno en analizar_partido_endpoint")
        raise HTTPException(status_code=500, detail="Error interno en el análisis.")
