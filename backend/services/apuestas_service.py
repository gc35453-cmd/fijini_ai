# backend/services/apuestas_service.py

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Tuple
from datetime import date

from sqlalchemy.orm import Session

from backend import models
from backend.schemas import ApuestaCreate
logger = logging.getLogger(__name__)

# Alias de tipo para más claridad
Apuesta = Dict[str, Any]

# ---------------------------------------------------------------------------
#  📌 DATOS SIMULADOS (placeholder)
#  En el futuro:
#   - Se reemplaza / complementa con datos reales desde la BD
#   - Se conectan cuotas reales desde APIs de casas de apuestas
#   - Se integran probabilidades desde el motor ML (ai_engine / model_service)
# ---------------------------------------------------------------------------

APUESTAS_SIMULADAS: List[Apuesta] = [
    {
        "id": 1,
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
    Ajusta la cantidad solicitada al rango válido [1, max_disponible].
    Lanza ValueError si la cantidad es inválida.
    """
    if cantidad <= 0:
        raise ValueError("La cantidad de apuestas debe ser mayor que 0.")

    if max_disponible <= 0:
        raise ValueError("No hay apuestas configuradas en el sistema.")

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


def obtener_recomendaciones_apuestas(
    cantidad: int = 2,
    min_probabilidad: float = 0.5,
) -> List[Apuesta]:
    """
    Devuelve una lista de recomendaciones de apuestas.

    🔹 Por ahora:
        - Usa la lista APUESTAS_SIMULADAS.
        - Permite filtrar por probabilidad mínima.
        - Ordena por probabilidad de mayor a menor.
        - Limita por `cantidad`.

    🔮 Futuro:
        - Tomar pronósticos desde el motor ML (analisis_service / ai_engine).
        - Enriquecer con cuotas reales de APIs externas.
        - Aplicar estrategia (Kelly, staking, gestión de banca, etc.).
    """

    if not APUESTAS_SIMULADAS:
        logger.warning("APUESTAS_SIMULADAS está vacío. No hay recomendaciones disponibles.")
        raise ValueError("No hay apuestas simuladas configuradas en el sistema.")

    if not (0.0 <= min_probabilidad <= 1.0):
        raise ValueError("min_probabilidad debe estar entre 0.0 y 1.0.")

    # Filtrar por probabilidad mínima
    candidatas = [
        a for a in APUESTAS_SIMULADAS
        if a.get("probabilidad") is not None and a["probabilidad"] >= min_probabilidad
    ]

    if not candidatas:
        logger.info(
            "No se encontraron apuestas con probabilidad >= %.2f",
            min_probabilidad,
        )
        return []

    # Ordenar por probabilidad descendente (más fuertes primero)
    candidatas.sort(key=lambda a: a.get("probabilidad", 0.0), reverse=True)

    # Ajustar cantidad al máximo disponible tras el filtro
    cantidad_ajustada = _normalizar_cantidad(cantidad, len(candidatas))

    return candidatas[:cantidad_ajustada]

def crear_apuesta(db: Session, datos: ApuestaCreate) -> models.Apuesta:
    """
    Crea una apuesta en la base de datos.

    - Opcionalmente valida que el partido exista.
    - Inserta en la tabla 'apuestas'.
    """

    # 🔎 (Opcional) asegurarse de que el partido exista
    partido = db.query(models.Partido).filter(models.Partido.id == datos.partido_id).first()
    if not partido:
        raise ValueError(f"No existe partido con id={datos.partido_id}")

    apuesta = models.Apuesta(
        usuario_id=datos.usuario_id,
        partido_id=datos.partido_id,
        tipo=datos.tipo,
        monto=datos.monto,
        # Si tu modelo tiene 'estado' con default en la BD, podés omitirlo
        # estado="pendiente",
    )

    db.add(apuesta)
    db.commit()
    db.refresh(apuesta)
    return apuesta

def actualizar_estado_apuesta(
    db: Session,
    apuesta_id: int,
    nuevo_estado: str,
) -> models.Apuesta:
    """
    Actualiza el estado de una apuesta y devuelve la apuesta actualizada.

    Lanza ValueError si la apuesta no existe.
    """
    apuesta = db.query(models.Apuesta).filter(models.Apuesta.id == apuesta_id).first()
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

    Filtros soportados:
    - usuario_id: filtra por el usuario dueño de la apuesta.
    - estado: pendiente, ganada, perdida, anulada.
    - partido_id: filtra por el id del partido.
    - fecha_desde / fecha_hasta: filtran por la fecha del partido asociado.
    """

    query = db.query(models.Apuesta)

    # Filtro por usuario
    if usuario_id is not None:
        query = query.filter(models.Apuesta.usuario_id == usuario_id)

    # Filtro por estado (pendiente, ganada, perdida, anulada)
    if estado is not None:
        query = query.filter(models.Apuesta.estado == estado)

    # Filtro por partido específico
    if partido_id is not None:
        query = query.filter(models.Apuesta.partido_id == partido_id)

    # Filtros por fecha usando la fecha del partido (models.Partido.fecha)
    if fecha_desde is not None or fecha_hasta is not None:
        # Unimos contra la tabla de partidos usando la relación 'partido'
        query = query.join(models.Apuesta.partido)

        if fecha_desde is not None:
            query = query.filter(models.Partido.fecha >= fecha_desde)

        if fecha_hasta is not None:
            query = query.filter(models.Partido.fecha <= fecha_hasta)

    total = query.count()

    offset = (page - 1) * page_size
    apuestas = (
        query
        .order_by(models.Apuesta.id.desc())
        .offset(offset)
        .limit(page_size)
        .all()
    )

    return total, apuestas
