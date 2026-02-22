# backend/services/apuestas_service.py

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Tuple
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from backend import models
from backend.schemas import ApuestaCreate

logger = logging.getLogger(__name__)

# Alias de tipo para más claridad
Apuesta = Dict[str, Any]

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

# ---------------------------------------------------------------------------
#  📌 DATOS SIMULADOS (placeholder)
# ---------------------------------------------------------------------------

APUESTAS_SIMULADAS: List[Apuesta] = [
    {
        "id": 1,
        "partido_id": None,
        "partido": "Boca Juniors vs River Plate",
        "mercado": "Más de 2.5 goles",
        "pick": "Over 2.5",
        "probabilidad": 0.72,
        "cuota": 1.90,
        "liga": "Liga Profesional Argentina",
        "origen": "simulado",
    },
    {
        "id": 2,
        "partido_id": None,
        "partido": "Real Madrid vs Barcelona",
        "mercado": "Ambos marcan",
        "pick": "BTTS Sí",
        "probabilidad": 0.68,
        "cuota": 1.85,
        "liga": "La Liga",
        "origen": "simulado",
    },
    {
        "id": 3,
        "partido_id": None,
        "partido": "Liverpool vs Arsenal",
        "mercado": "Ganador del partido",
        "pick": "Liverpool",
        "probabilidad": 0.61,
        "cuota": 2.05,
        "liga": "Premier League",
        "origen": "simulado",
    },
]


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


def _obtener_recomendaciones_simuladas(
    cantidad: int = 2,
    min_probabilidad: float = 0.5,
) -> List[Apuesta]:
    """
    Versión basada SOLO en APUESTAS_SIMULADAS.
    Se usa como fallback cuando no hay análisis reales suficientes.
    """
    if not APUESTAS_SIMULADAS:
        logger.warning(
            "APUESTAS_SIMULADAS está vacío. No hay recomendaciones disponibles."
        )
        raise ValueError("No hay apuestas simuladas configuradas en el sistema.")

    if not (0.0 <= min_probabilidad <= 1.0):
        raise ValueError("min_probabilidad debe estar entre 0.0 y 1.0.")

    candidatas = [
        a
        for a in APUESTAS_SIMULADAS
        if a.get("probabilidad") is not None
        and a["probabilidad"] >= min_probabilidad
    ]

    if not candidatas:
        logger.info(
            "No se encontraron apuestas simuladas con probabilidad >= %.2f",
            min_probabilidad,
        )
        return []

    candidatas.sort(
        key=lambda a: a.get("probabilidad", 0.0),
        reverse=True,
    )

    cantidad_ajustada = _normalizar_cantidad(cantidad, len(candidatas))
    return candidatas[:cantidad_ajustada]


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

    Placeholder hasta integrar una API de cuotas real.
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
) -> bool:
    """
    Reglas básicas de "pro apostador" para decidir si una oportunidad se muestra:
    - Confianza mínima del modelo.
    - Probabilidad mínima para el pick.
    - EV mínimo.
    - Cuotas dentro de un rango razonable.
    """
    confianza = analisis.confianza or 0.0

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
) -> List[Apuesta]:
    """
    Lee los últimos análisis IA y construye recomendaciones 1X2 aplicando reglas
    de 'pro apostador'. Si nada pasa el filtro, devuelve lista vacía.
    """
    from sqlalchemy import desc

    ahora = datetime.now(timezone.utc)
    limite_fecha = ahora - timedelta(days=dias_max)

    query = (
        db.query(models.AnalisisIA)
        .filter(models.AnalisisIA.fecha_analisis >= limite_fecha)
        .order_by(desc(models.AnalisisIA.fecha_analisis))
    )
    if partido_id is not None:
        query = query.filter(models.AnalisisIA.partido_id == int(partido_id))

    analisis_list: List[models.AnalisisIA] = query.limit(200).all()
    if not analisis_list:
        logger.info(
            "No hay análisis recientes en la base para generar recomendaciones."
        )
        return []

    recomendaciones: List[Apuesta] = []

    for analisis in analisis_list:
        resolved = _resolver_pick_y_probabilidad(analisis)
        if not resolved:
            continue

        pick, prob_pick = resolved

        if prob_pick < min_probabilidad_modelo:
            continue

        cuotas = _calcular_cuotas_fair(
            analisis.probabilidad_local,
            analisis.probabilidad_empate,
            analisis.probabilidad_visitante,
        )
        cuota_pick = cuotas.get(pick)
        if cuota_pick is None:
            continue

        # EV esperado para stake 1: EV = p * cuota - 1
        ev = prob_pick * cuota_pick - 1.0

        if not _aplicar_reglas_pro_apostador(
            analisis=analisis,
            pick=pick,
            prob_pick=prob_pick,
            cuota_pick=cuota_pick,
            ev=ev,
        ):
            continue

        partido = analisis.partido  # puede ser None
        liga = partido.liga if partido else None

        recomendaciones.append(
            {
                "id": analisis.id,
                "partido_id": int(analisis.partido_id) if analisis.partido_id is not None else None,
                "partido": f"{analisis.equipo_local} vs {analisis.equipo_visitante}",
                "mercado": "1X2",
                "pick": pick,
                "probabilidad": float(round(prob_pick, 4)),
                "cuota": float(round(cuota_pick, 2)),
                "liga": liga,
                "origen": "analisis_ml",
            }
        )

    if not recomendaciones:
        return []

    # --- NUEVO: dejar solo la mejor recomendación por partido ---
    unicos: Dict[str, Apuesta] = {}
    for rec in recomendaciones:
        key = rec["partido"]  # si en el futuro guardás partido_id, podés usar eso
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
    return recomendaciones[:cantidad_ajustada]

def obtener_recomendaciones_apuestas(
    cantidad: int = 2,
    min_probabilidad: float = 0.5,
    db: Optional[Session] = None,
    partido_id: Optional[int] = None,
    allow_simulated: bool = True,
) -> List[Apuesta]:
    """
    Punto de entrada principal usado por el router de /apuestas/recomendar.

    Lógica:
    1) Intenta generar recomendaciones desde AnalisisIA (motor ML).
    2) Si no hay ninguna que pase los filtros, cae al modo simulado
       usando APUESTAS_SIMULADAS, para no dejar la pantalla vacía.
    """
    from backend.database import SessionLocal

    owns_session = False
    if db is None:
        db = SessionLocal()
        owns_session = True

    try:
        reales = _generar_recomendaciones_desde_analisis(
            db=db,
            cantidad=cantidad,
            min_probabilidad_modelo=min_probabilidad,
            partido_id=partido_id,
        )
        if reales:
            return reales

        # En modo contextual por partido, evitamos mezclar simuladas.
        if partido_id is not None or not allow_simulated:
            return []

        return _obtener_recomendaciones_simuladas(
            cantidad=cantidad,
            min_probabilidad=min_probabilidad,
        )
    finally:
        if owns_session and db is not None:
            db.close()

def obtener_recomendaciones_categorizadas(
    cantidad: int = 10,
    min_probabilidad: float = 0.4,
    db: Optional[Session] = None,
    partido_id: Optional[int] = None,
    allow_simulated: bool = True,
) -> Dict[str, List[Apuesta]]:
    """
    Variante de alto nivel que:
    1) Usa obtener_recomendaciones_apuestas para construir la lista base.
    2) Clasifica cada apuesta en Pro / Valor / Soñadora según probabilidad,
       cuota y valor esperado.
    3) Devuelve un diccionario con las listas agrupadas.
    """
    recomendaciones = obtener_recomendaciones_apuestas(
        cantidad=cantidad,
        min_probabilidad=min_probabilidad,
        db=db,
        partido_id=partido_id,
        allow_simulated=allow_simulated,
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
