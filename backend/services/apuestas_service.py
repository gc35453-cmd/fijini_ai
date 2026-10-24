# backend/services/apuestas_service.py

from __future__ import annotations

import json
import logging
from collections import defaultdict
from typing import Any, Dict, List, Optional, Tuple
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend import models
from backend.schemas import ApuestaCreate
from backend.services import recommendation_guardrails_metrics
from backend.utils import _to_utc_datetime

logger = logging.getLogger(__name__)

# Alias de tipo para más claridad
Apuesta = Dict[str, Any]

# Hardening defaults for global recommendation freshness.
DEFAULT_MAX_ANALYSIS_AGE_MINUTES: int = 240
MAX_FUTURE_ANALYSIS_SKEW_MINUTES: int = 10

# ---------------------------------------------------------------------------
#  Market constants for multi-market recommendations
# ---------------------------------------------------------------------------

_SIGNAL_MARKET_IDS = (1, 5, 8)

_MARKET_NAMES: Dict[int, str] = {
    1: "1X2",
    5: "Goles O/U 2.5",
    8: "Ambos Anotan",
}

_SELECTION_TO_PICK: Dict[int, Dict[str, str]] = {
    1: {"Home": "Local", "Draw": "Empate", "Away": "Visitante"},
    8: {"Yes": "Sí", "No": "No"},
}

# Model selection → kelly_json key mapping
_SELECTION_TO_MODEL_KEY: Dict[int, Dict[str, str]] = {
    1: {"Home": "home", "Draw": "draw", "Away": "away"},
    8: {"Yes": "yes", "No": "no"},
}

_MARKET_THRESHOLDS: Dict[int, Dict[str, float]] = {
    1: {"min_confianza": 0.70, "min_prob_pick": 0.55, "min_cuota": 1.40, "max_cuota": 6.0, "min_ev": 0.03},
    5: {"min_confianza": 0.52, "min_prob_pick": 0.48, "min_cuota": 1.10, "max_cuota": 6.0, "min_ev": 0.03},
    8: {"min_confianza": 0.52, "min_prob_pick": 0.48, "min_cuota": 1.10, "max_cuota": 6.0, "min_ev": 0.03},
}
_DEFAULT_THRESHOLDS = _MARKET_THRESHOLDS[1]


def _to_cutoff_utc(value: object) -> Optional[datetime]:
    dt = _to_utc_datetime(value)
    if dt is None:
        return None
    return dt


def _analysis_timestamp_guardrail_reason(
    analysis_ts: Optional[datetime],
    *,
    now_utc: datetime,
    max_age_minutes: int,
    max_future_skew_minutes: int,
) -> Optional[str]:
    if analysis_ts is None:
        return "service_skip_analysis_timestamp_missing"

    age_seconds = (now_utc - analysis_ts).total_seconds()
    max_age_seconds = float(max(0, int(max_age_minutes))) * 60.0
    max_future_skew_seconds = float(max(0, int(max_future_skew_minutes))) * 60.0

    # Reject stale analyses.
    if age_seconds > max_age_seconds:
        return "service_skip_analysis_stale"

    # Reject analyses too far in the future (clock skew / bad data).
    if age_seconds < -max_future_skew_seconds:
        return "service_skip_analysis_future_skew"

    return None


def _recomendacion_dedupe_key(rec: Apuesta) -> object:
    """Dedupe by (partido_id, mercado, pick) to allow multi-market recommendations."""
    raw_partido_id = rec.get("partido_id")
    mercado = rec.get("mercado", "1X2")
    pick = rec.get("pick", "")
    if raw_partido_id is not None:
        try:
            return ("partido_id", int(raw_partido_id), mercado, pick)
        except (TypeError, ValueError):
            pass
    return ("partido", str(rec.get("partido") or "").strip().lower(), mercado, pick)


# ---------------------------------------------------------------------------
#  Signal helpers: bridge prematch_value_signals → recommendations
# ---------------------------------------------------------------------------

def _fetch_signals_batch(
    db: Session,
    fixture_ids: List[int],
    snapshot_date: str,
) -> Dict[int, List[dict]]:
    """Load real value signals from prematch_value_signals in one batch query.

    Returns {fixture_id: [best_signal_per_selection, ...]}.
    Handles missing table gracefully (pipeline may not have run yet).
    """
    if not fixture_ids:
        return {}

    placeholders = ", ".join(f":fid{i}" for i in range(len(fixture_ids)))
    params = {f"fid{i}": fid for i, fid in enumerate(fixture_ids)}
    params["snap"] = snapshot_date

    sql = text(f"""
        SELECT fixture_id, market_id, market_name, selection,
               odd_exec, fair_odds, edge, ev_market, p_ref_novig,
               computed_at_utc
        FROM prematch_value_signals
        WHERE fixture_id IN ({placeholders})
          AND snapshot_date = :snap
          AND status IN ('NS', 'TBD', 'TBA')
          AND market_id IN (1, 5, 8)
        ORDER BY
            fixture_id,
            market_id,
            selection,
            (CASE WHEN ev_market IS NULL THEN 1 ELSE 0 END) ASC,
            ev_market DESC,
            computed_at_utc DESC,
            edge DESC
    """)

    try:
        rows = db.execute(sql, params).mappings().all()
    except SQLAlchemyError as exc:
        if "no such table" in str(exc).lower():
            logger.info("prematch_value_signals table not found — pipeline may not have run yet.")
            return {}
        raise

    # Dedup: keep best row per (fixture_id, market_id, selection)
    seen: set = set()
    result: Dict[int, List[dict]] = defaultdict(list)
    for row in rows:
        key = (row["fixture_id"], row["market_id"], row["selection"])
        if key in seen:
            continue
        seen.add(key)
        result[int(row["fixture_id"])].append(dict(row))

    return dict(result)


def _get_model_prob_for_signal(
    analisis: models.AnalisisIA,
    market_id: int,
    selection: str,
) -> Optional[float]:
    """Extract the model probability for a specific market/selection from kelly_json."""
    model_markets = analisis.kelly_dict.get("model_markets", {})
    market_data = model_markets.get(str(market_id))
    if not market_data or not isinstance(market_data, dict):
        return None

    # Map selection label → model key
    if market_id == 5:
        # "Over 2.5" → "over", "Under 2.5" → "under" (line-independent)
        if selection.startswith("Over"):
            model_key = "over"
        elif selection.startswith("Under"):
            model_key = "under"
        else:
            return None
    else:
        mapping = _SELECTION_TO_MODEL_KEY.get(market_id, {})
        model_key = mapping.get(selection)
        if model_key is None:
            return None

    prob = market_data.get(model_key)
    if prob is not None and isinstance(prob, (int, float)) and prob > 0:
        return float(prob)
    return None


def _get_signal_confianza(
    analisis: models.AnalisisIA,
    market_id: int,
) -> Optional[float]:
    """Get per-market confidence from kelly_json model data.

    For market 1 or missing data, falls back to analisis.confianza.
    """
    if market_id == 1:
        return None  # let _aplicar_reglas_pro_apostador use analisis.confianza
    model_markets = analisis.kelly_dict.get("model_markets", {})
    market_data = model_markets.get(str(market_id))
    if market_data and isinstance(market_data, dict):
        probs = [v for v in market_data.values() if isinstance(v, (int, float)) and v > 0]
        if probs:
            return float(max(probs))
    return None  # fallback to analisis.confianza


def _map_signal_pick(market_id: int, selection: str) -> str:
    """Map prematch_value_signals selection label to Spanish pick label."""
    if market_id == 5:
        return selection  # "Over 2.5", "Under 2.5" — kept as-is
    return _SELECTION_TO_PICK.get(market_id, {}).get(selection, selection)

# ---------------------------------------------------------------------------
#  📈 UTILIDADES DE VALOR ESPERADO Y CLASIFICACIÓN DE RIESGO
# ---------------------------------------------------------------------------

def calcular_valor_esperado(probabilidad: float, cuota: float) -> float:
    """
    Calcula el valor esperado (EV) por unidad apostada.
    EV = p * cuota - 1  (si apostás 1 unidad).
    EV > 0 implica valor esperado positivo.
    """
    prob_f = float(probabilidad)
    cuota_f = float(cuota)
    return prob_f * cuota_f - 1.0

def clasificar_apuesta_por_riesgo(
    probabilidad: float,
    cuota: float,
) -> Tuple[str, str, float, float]:
    """
    Clasifica una apuesta en:
    - categoria: "pro" | "valor" | "sonadora"
    - riesgo: "bajo" | "medio" | "alto"
    - ev: valor esperado
    - stake_sugerido: % de banca sugerido (ej. 1.0 = 1%)

    Los umbrales iniciales están pensados para poder ajustarse más adelante
    con datos reales (ROI por categoría).
    """
    ev = calcular_valor_esperado(probabilidad, cuota)

    # Valores por defecto (zona "valor" genérica)
    categoria = "valor"
    riesgo = "medio"
    stake_sugerido = 0.5  # 0.5 % de banca

    # Apuestas Pro (núcleo de estrategia)
    if probabilidad >= 0.65 and 1.40 <= cuota <= 3.0 and ev >= 0.03:
        categoria = "pro"
        riesgo = "bajo"
        stake_sugerido = 1.0  # 1 % de banca

    # Apuestas de Valor (riesgo medio)
    elif 0.52 <= probabilidad < 0.65 and 1.70 <= cuota <= 5.0 and ev >= 0.05:
        categoria = "valor"
        riesgo = "medio"
        stake_sugerido = 0.75  # 0.75 % de banca

    # Apuestas Soñadoras (cuotas altas)
    elif 0.25 <= probabilidad < 0.52 and cuota >= 5.0 and ev >= 0.08:
        categoria = "sonadora"
        riesgo = "alto"
        stake_sugerido = 0.25  # 0.25 % de banca

    return categoria, riesgo, ev, stake_sugerido


def obtener_apuesta_por_id(db: Session, apuesta_id: int) -> Optional[models.Apuesta]:
    """
    Devuelve una apuesta por su ID o None si no existe.
    """
    return db.query(models.Apuesta).filter(models.Apuesta.id == apuesta_id).first()


def _normalizar_cantidad(cantidad: int, max_disponible: int) -> int:
    """
    Asegura que la cantidad solicitada esté entre 0 y max_disponible.
    Si no hay disponibles o la cantidad es <= 0, devuelve 0.
    """
    if max_disponible <= 0 or cantidad <= 0:
        return 0

    if cantidad > max_disponible:
        logger.info(
            "Cantidad solicitada (%s) mayor que las disponibles (%s). "
            "Se devolverán %s.",
            cantidad,
            max_disponible,
            max_disponible,
        )
        return max_disponible

    return cantidad



# ---------------------------------------------------------------------------
#  🔍 Helpers para construir recomendaciones desde AnalisisIA (ML)
# ---------------------------------------------------------------------------

def _resolver_pick_y_probabilidad(
    analisis: models.AnalisisIA,
) -> Optional[Tuple[str, float]]:
    """
    A partir de un registro de AnalisisIA, determina:
    - el pick recomendado (Local / Empate / Visitante)
    - la probabilidad asociada a ese pick

    Si no hay recomendación explícita, usa el resultado más probable.
    """
    rec = (analisis.recomendacion or "").strip().lower()

    mapping = {
        "local": ("Local", analisis.probabilidad_local),
        "1": ("Local", analisis.probabilidad_local),
        "empate": ("Empate", analisis.probabilidad_empate),
        "x": ("Empate", analisis.probabilidad_empate),
        "visitante": ("Visitante", analisis.probabilidad_visitante),
        "2": ("Visitante", analisis.probabilidad_visitante),
    }

    if rec in mapping:
        pick, prob = mapping[rec]
    else:
        probs = {
            "Local": analisis.probabilidad_local,
            "Empate": analisis.probabilidad_empate,
            "Visitante": analisis.probabilidad_visitante,
        }
        probs_validas = {k: v for k, v in probs.items() if v is not None}
        if not probs_validas:
            return None
        pick = max(probs_validas, key=probs_validas.get)
        prob = probs_validas[pick]

    if prob is None:
        return None

    try:
        prob_f = float(prob)
    except (TypeError, ValueError):
        return None

    return pick, prob_f


def _calcular_cuotas_fair(
    p_local: float,
    p_empate: float,
    p_visitante: float,
    margen_casa: float = 0.05,
) -> Dict[str, float]:
    """
    Calcula cuotas "justas" (inverso de la probabilidad) y les aplica
    un pequeño margen de casa para simular cuotas reales.

    Usado como fallback cuando prematch_value_signals no tiene datos
    (pipeline no corrió, match_id no numérico, etc.). Para odds reales,
    se usa _fetch_signals_batch → prematch_value_signals.odd_exec.
    """
    pL = p_local or 0.0
    pE = p_empate or 0.0
    pV = p_visitante or 0.0

    total = pL + pE + pV
    if total <= 0:
        return {"Local": 2.0, "Empate": 3.0, "Visitante": 3.0}

    pL = max(pL / total, 1e-6)
    pE = max(pE / total, 1e-6)
    pV = max(pV / total, 1e-6)

    def cuota(p: float) -> float:
        return round((1.0 / p) * (1.0 + margen_casa), 2)

    return {
        "Local": cuota(pL),
        "Empate": cuota(pE),
        "Visitante": cuota(pV),
    }


def _aplicar_reglas_pro_apostador(
    analisis: models.AnalisisIA,
    pick: str,
    prob_pick: float,
    cuota_pick: float,
    ev: float,
    min_confianza: float = 0.7,
    min_ev: float = 0.03,
    min_prob_pick: float = 0.55,
    min_cuota: float = 1.4,
    max_cuota: float = 6.0,
    confianza_override: Optional[float] = None,
) -> bool:
    """
    Reglas básicas de "pro apostador" para decidir si una oportunidad se muestra:
    - Confianza mínima del modelo.
    - Probabilidad mínima para el pick.
    - EV mínimo.
    - Cuotas dentro de un rango razonable.
    """
    confianza = confianza_override if confianza_override is not None else (analisis.confianza or 0.0)

    if confianza < min_confianza:
        return False

    if prob_pick < min_prob_pick:
        return False

    if cuota_pick < min_cuota or cuota_pick > max_cuota:
        return False

    if ev < min_ev:
        return False

    return True

def _generar_recomendaciones_desde_analisis(
    db: Session,
    cantidad: int,
    min_probabilidad_modelo: float,
    dias_max: int = 7,
    partido_id: Optional[int] = None,
    operating_day: Optional[date] = None,
    require_real_partido: bool = True,
    min_kickoff_utc: Optional[datetime] = None,
    max_analysis_age_minutes: int = DEFAULT_MAX_ANALYSIS_AGE_MINUTES,
    max_future_analysis_skew_minutes: int = MAX_FUTURE_ANALYSIS_SKEW_MINUTES,
) -> List[Apuesta]:
    """
    Lee los últimos análisis IA y construye recomendaciones multi-mercado
    aplicando reglas de 'pro apostador'.

    Si prematch_value_signals tiene datos para el fixture, usa odds reales
    y genera recomendaciones para mercados 1, 5, 8. Si no, cae al
    fallback de cuotas sintéticas solo 1X2.
    """
    from sqlalchemy import desc

    ahora = datetime.now(timezone.utc)
    limite_fecha = ahora - timedelta(days=dias_max)
    kickoff_cutoff = _to_cutoff_utc(min_kickoff_utc)
    if kickoff_cutoff is None:
        kickoff_cutoff = ahora

    query = (
        db.query(models.AnalisisIA)
        .filter(models.AnalisisIA.fecha_analisis >= limite_fecha)
        .order_by(desc(models.AnalisisIA.fecha_analisis))
    )
    if partido_id is not None:
        query = query.filter(models.AnalisisIA.partido_id == int(partido_id))

    analisis_list: List[models.AnalisisIA] = query.limit(200).all()
    guardrail_counts: Dict[str, int] = {}

    def _bump_guardrail(key: str, count: int = 1) -> None:
        if count <= 0:
            return
        guardrail_counts[key] = int(guardrail_counts.get(key, 0)) + int(count)

    if not analisis_list:
        logger.info(
            "No hay análisis recientes en la base para generar recomendaciones."
        )
        _bump_guardrail("service_skip_no_recent_analysis")
        recommendation_guardrails_metrics.increment_many(guardrail_counts)
        return []

    # --- Batch-load real value signals (avoids N+1) ---
    fixture_id_map: Dict[int, int] = {}  # {partido_id: fixture_id}
    for analisis in analisis_list:
        partido = analisis.partido
        if partido and partido.match_id:
            try:
                fixture_id_map[analisis.partido_id] = int(partido.match_id)
            except (TypeError, ValueError):
                pass  # non-numeric match_id → synthetic fallback

    snap_date = (operating_day or ahora.date()).isoformat()
    signals_by_fixture = _fetch_signals_batch(
        db, list(set(fixture_id_map.values())), snap_date,
    )

    recomendaciones: List[Apuesta] = []

    for analisis in analisis_list:
        partido = analisis.partido

        if require_real_partido and (analisis.partido_id is None or partido is None):
            _bump_guardrail("service_skip_missing_real_partido")
            continue

        analisis_ts = _to_utc_datetime(analisis.fecha_analisis)
        ts_guardrail_reason = _analysis_timestamp_guardrail_reason(
            analysis_ts=analisis_ts,
            now_utc=ahora,
            max_age_minutes=max_analysis_age_minutes,
            max_future_skew_minutes=max_future_analysis_skew_minutes,
        )
        if ts_guardrail_reason is not None:
            _bump_guardrail(ts_guardrail_reason)
            continue

        partido_kickoff_utc = _to_utc_datetime(partido.fecha) if partido is not None else None
        if partido_kickoff_utc is None:
            _bump_guardrail("service_skip_missing_kickoff")
            continue
        if partido_kickoff_utc < kickoff_cutoff:
            _bump_guardrail("service_skip_kickoff_before_cutoff")
            continue

        if operating_day is not None:
            partido_operating_day = partido_kickoff_utc.date()
            if partido_operating_day is None or partido_operating_day != operating_day:
                _bump_guardrail("service_skip_operating_day_mismatch")
                continue

        liga = partido.liga if partido else None
        partido_label = f"{analisis.equipo_local} vs {analisis.equipo_visitante}"
        pid = int(analisis.partido_id) if analisis.partido_id is not None else None

        # --- Try real signals first ---
        fixture_id = fixture_id_map.get(analisis.partido_id)
        signals = signals_by_fixture.get(fixture_id, []) if fixture_id else []

        if signals:
            for sig in signals:
                market_id = int(sig["market_id"])
                selection = str(sig["selection"])
                odd_exec = sig["odd_exec"]
                ev_market = sig["ev_market"]

                if odd_exec is None or odd_exec <= 0:
                    _bump_guardrail("service_skip_signal_invalid_odds")
                    continue

                # Probability: model from kelly_json primary, p_ref_novig fallback
                model_prob = _get_model_prob_for_signal(analisis, market_id, selection)
                p_ref = sig.get("p_ref_novig")
                probabilidad = model_prob or (float(p_ref) if p_ref and p_ref > 0 else None)
                if probabilidad is None or probabilidad <= 0:
                    _bump_guardrail("service_skip_signal_no_probability")
                    continue

                if probabilidad < min_probabilidad_modelo:
                    _bump_guardrail("service_skip_probability_below_min")
                    continue

                ev = float(ev_market) if ev_market is not None else (probabilidad * float(odd_exec) - 1.0)

                # Per-market thresholds
                thresholds = _MARKET_THRESHOLDS.get(market_id, _DEFAULT_THRESHOLDS)
                confianza_for_market = _get_signal_confianza(analisis, market_id)

                if not _aplicar_reglas_pro_apostador(
                    analisis=analisis,
                    pick=_map_signal_pick(market_id, selection),
                    prob_pick=probabilidad,
                    cuota_pick=float(odd_exec),
                    ev=ev,
                    confianza_override=confianza_for_market,
                    **thresholds,
                ):
                    _bump_guardrail("service_skip_pro_rules_filtered")
                    continue

                recomendaciones.append({
                    "id": analisis.id * 1000 + market_id,
                    "partido_id": pid,
                    "partido": partido_label,
                    "mercado": _MARKET_NAMES.get(market_id, f"Market {market_id}"),
                    "pick": _map_signal_pick(market_id, selection),
                    "probabilidad": float(round(probabilidad, 4)),
                    "cuota": float(round(odd_exec, 2)),
                    "liga": liga,
                    "origen": "analisis_ml",
                })
        else:
            # --- Fallback: synthetic 1X2 odds ---
            resolved = _resolver_pick_y_probabilidad(analisis)
            if not resolved:
                _bump_guardrail("service_skip_pick_resolution_failed")
                continue

            pick, prob_pick = resolved

            if prob_pick < min_probabilidad_modelo:
                _bump_guardrail("service_skip_probability_below_min")
                continue

            cuotas = _calcular_cuotas_fair(
                analisis.probabilidad_local,
                analisis.probabilidad_empate,
                analisis.probabilidad_visitante,
            )
            cuota_pick = cuotas.get(pick)
            if cuota_pick is None:
                _bump_guardrail("service_skip_missing_cuota")
                continue

            ev = prob_pick * cuota_pick - 1.0

            if not _aplicar_reglas_pro_apostador(
                analisis=analisis,
                pick=pick,
                prob_pick=prob_pick,
                cuota_pick=cuota_pick,
                ev=ev,
            ):
                _bump_guardrail("service_skip_pro_rules_filtered")
                continue

            recomendaciones.append({
                "id": analisis.id * 1000 + 1,
                "partido_id": pid,
                "partido": partido_label,
                "mercado": "1X2",
                "pick": pick,
                "probabilidad": float(round(prob_pick, 4)),
                "cuota": float(round(cuota_pick, 2)),
                "liga": liga,
                "origen": "analisis_ml",
            })

    if not recomendaciones:
        _bump_guardrail("service_recommendations_empty_after_filters")
        recommendation_guardrails_metrics.increment_many(guardrail_counts)
        return []

    # --- NUEVO: dejar solo la mejor recomendación por partido ---
    unicos: Dict[object, Apuesta] = {}
    for rec in recomendaciones:
        key = _recomendacion_dedupe_key(rec)
        actual = unicos.get(key)
        if actual is None or rec["probabilidad"] > actual["probabilidad"]:
            unicos[key] = rec

    recomendaciones = list(unicos.values())
    # -------------------------------------------------------------

    recomendaciones.sort(
        key=lambda a: (a.get("probabilidad", 0.0), a.get("cuota", 0.0)),
        reverse=True,
    )

    cantidad_ajustada = _normalizar_cantidad(cantidad, len(recomendaciones))
    selected = recomendaciones[:cantidad_ajustada]
    _bump_guardrail("service_recommendations_emitted", len(selected))
    recommendation_guardrails_metrics.increment_many(guardrail_counts)
    return selected

def obtener_recomendaciones_apuestas(
    cantidad: int = 2,
    min_probabilidad: float = 0.5,
    db: Optional[Session] = None,
    partido_id: Optional[int] = None,
    allow_simulated: bool = False,
    operating_day: Optional[date] = None,
    require_real_partido: bool = True,
    min_kickoff_utc: Optional[datetime] = None,
    max_analysis_age_minutes: int = DEFAULT_MAX_ANALYSIS_AGE_MINUTES,
    max_future_analysis_skew_minutes: int = MAX_FUTURE_ANALYSIS_SKEW_MINUTES,
) -> List[Apuesta]:
    """
    Punto de entrada principal usado por el router de /apuestas/recomendar.

    Genera recomendaciones desde AnalisisIA (motor ML).
    Returns an empty list when no recommendations pass the filters.

    Note: allow_simulated is accepted for backward-compat but ignored
    (simulated recommendations were removed in PR-7 remediation).
    """
    from backend.database import SessionLocal

    owns_session = False
    if db is None:
        db = SessionLocal()
        owns_session = True

    try:
        return _generar_recomendaciones_desde_analisis(
            db=db,
            cantidad=cantidad,
            min_probabilidad_modelo=min_probabilidad,
            partido_id=partido_id,
            operating_day=operating_day,
            require_real_partido=require_real_partido,
            min_kickoff_utc=min_kickoff_utc,
            max_analysis_age_minutes=max_analysis_age_minutes,
            max_future_analysis_skew_minutes=max_future_analysis_skew_minutes,
        )
    finally:
        if owns_session and db is not None:
            db.close()

def obtener_recomendaciones_categorizadas(
    cantidad: int = 10,
    min_probabilidad: float = 0.4,
    db: Optional[Session] = None,
    partido_id: Optional[int] = None,
    allow_simulated: bool = False,
    operating_day: Optional[date] = None,
    require_real_partido: bool = True,
    min_kickoff_utc: Optional[datetime] = None,
    max_analysis_age_minutes: int = DEFAULT_MAX_ANALYSIS_AGE_MINUTES,
    max_future_analysis_skew_minutes: int = MAX_FUTURE_ANALYSIS_SKEW_MINUTES,
) -> Dict[str, List[Apuesta]]:
    """
    Variante de alto nivel que:
    1) Usa obtener_recomendaciones_apuestas para construir la lista base.
    2) Clasifica cada apuesta en Pro / Valor / Soñadora según probabilidad,
       cuota y valor esperado.
    3) Devuelve un diccionario con las listas agrupadas.

    Note: allow_simulated is accepted for backward-compat but ignored.
    """
    recomendaciones = obtener_recomendaciones_apuestas(
        cantidad=cantidad,
        min_probabilidad=min_probabilidad,
        db=db,
        partido_id=partido_id,
        allow_simulated=allow_simulated,
        operating_day=operating_day,
        require_real_partido=require_real_partido,
        min_kickoff_utc=min_kickoff_utc,
        max_analysis_age_minutes=max_analysis_age_minutes,
        max_future_analysis_skew_minutes=max_future_analysis_skew_minutes,
    )

    resultado: Dict[str, List[Apuesta]] = {
        "pro": [],
        "valor": [],
        "sonadoras": [],
    }

    for apuesta in recomendaciones:
        prob = float(apuesta.get("probabilidad", 0.0))
        cuota = float(apuesta.get("cuota", 1.0))

        categoria, riesgo, ev, stake = clasificar_apuesta_por_riesgo(
            probabilidad=prob,
            cuota=cuota,
        )

        apuesta_enriquecida = dict(apuesta)
        apuesta_enriquecida.update(
            {
                "categoria": categoria,
                "riesgo": riesgo,
                "ev": ev,
                "stake_sugerido": stake,
            }
        )

        if categoria == "pro":
            resultado["pro"].append(apuesta_enriquecida)
        elif categoria == "sonadora":
            resultado["sonadoras"].append(apuesta_enriquecida)
        else:
            resultado["valor"].append(apuesta_enriquecida)

    return resultado

def crear_apuesta(db: Session, datos: ApuestaCreate, *, usuario_id: int) -> models.Apuesta:
    """
    Crea una apuesta en la base de datos.
    - usuario_id viene del token autenticado (no del body).
    - Valida que el partido exista.
    - Inserta en la tabla 'apuestas'.
    """
    partido = (
        db.query(models.Partido)
        .filter(models.Partido.id == datos.partido_id)
        .first()
    )
    if not partido:
        raise ValueError(f"No existe partido con id={datos.partido_id}")

    apuesta = models.Apuesta(
        usuario_id=usuario_id,
        partido_id=datos.partido_id,
        tipo=datos.tipo,
        monto=datos.monto,
    )

    db.add(apuesta)
    db.commit()
    db.refresh(apuesta)
    return apuesta


def actualizar_estado_apuesta(
    db: Session,
    apuesta_id: int,
    nuevo_estado: str,
    *,
    usuario_id: int,
) -> models.Apuesta:
    """
    Actualiza el estado de una apuesta y devuelve la apuesta actualizada.
    Lanza ValueError si la apuesta no existe o no pertenece al usuario.
    """
    apuesta = (
        db.query(models.Apuesta)
        .filter(models.Apuesta.id == apuesta_id, models.Apuesta.usuario_id == usuario_id)
        .first()
    )
    if not apuesta:
        raise ValueError(f"No existe apuesta con id={apuesta_id}")

    apuesta.estado = nuevo_estado
    db.commit()
    db.refresh(apuesta)
    return apuesta


def obtener_historial_apuestas(
    db: Session,
    page: int = 1,
    page_size: int = 20,
    usuario_id: Optional[int] = None,
    estado: Optional[str] = None,
    fecha_desde: Optional[date] = None,
    fecha_hasta: Optional[date] = None,
    partido_id: Optional[int] = None,
) -> Tuple[int, List[models.Apuesta]]:
    """
    Devuelve (total, lista_de_apuestas) con paginación y filtros opcionales.
    """
    query = db.query(models.Apuesta)

    if usuario_id is not None:
        query = query.filter(models.Apuesta.usuario_id == usuario_id)

    if estado is not None:
        query = query.filter(models.Apuesta.estado == estado)

    if partido_id is not None:
        query = query.filter(models.Apuesta.partido_id == partido_id)

    if fecha_desde is not None or fecha_hasta is not None:
        query = query.join(models.Apuesta.partido)
        if fecha_desde is not None:
            query = query.filter(models.Partido.fecha >= fecha_desde)
        if fecha_hasta is not None:
            query = query.filter(models.Partido.fecha <= fecha_hasta)

    total = query.count()

    offset = (page - 1) * page_size
    apuestas = (
        query.order_by(models.Apuesta.id.desc())
        .offset(offset)
        .limit(page_size)
        .all()
    )

    return total, apuestas
