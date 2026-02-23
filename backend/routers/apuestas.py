# backend/routers/apuestas.py

import logging
from math import ceil
from typing import List, Optional
from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.deps.auth import get_current_user
from backend.models import Usuario
from backend.schemas import (
    ApuestaCreate,
    ApuestaResponse,
    ApuestaHistorialResponse,
    ApuestaRecomendada,
    ApuestaUpdateEstado,
    EstadoApuesta,
    ApuestasRecomendadasCategorizadas,
)
from backend.services import apuestas_service, recommendation_guardrails_metrics

router = APIRouter(
    prefix="/apuestas",
    tags=["Apuestas"],
)
logger = logging.getLogger(__name__)
PUBLIC_RECOMMENDATIONS_ALLOW_SIMULATED = False


def _resolve_operating_day(operating_date: Optional[date]) -> date:
    today_utc = datetime.now(timezone.utc).date()
    if operating_date is None:
        return today_utc
    if operating_date != today_utc:
        recommendation_guardrails_metrics.increment(
            "router_reject_fecha_operativa_distinta_hoy"
        )
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "fecha_operativa debe coincidir con la fecha UTC actual "
                f"({today_utc.isoformat()})."
            ),
        )
    return today_utc


# ---------------------------------------------------------------------------
#  POST /apuestas  -> crear apuesta
# ---------------------------------------------------------------------------

@router.post(
    "",
    response_model=ApuestaResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Crear una apuesta",
    description="Crea una nueva apuesta asociada a un usuario y a un partido.",
)
async def crear_apuesta_endpoint(
    datos: ApuestaCreate,
    current_user: Usuario = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Crea una apuesta en la base de datos.
    El usuario se obtiene del token autenticado.
    """
    try:
        apuesta = apuestas_service.crear_apuesta(db, datos, usuario_id=current_user.id)
        return apuesta
    except ValueError as exc:
        # Ejemplo: partido no existe
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        )
    except Exception as exc:
        logger.exception("Error al crear apuesta: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Error interno al crear la apuesta.",
        )

# ---------------------------------------------------------------------------
#  GET /apuestas/historial  -> historial paginado
# ---------------------------------------------------------------------------

@router.get(
    "/historial",
    response_model=ApuestaHistorialResponse,
    summary="Historial de apuestas",
    description="Devuelve el historial de apuestas con paginación y filtros opcionales.",
)
async def historial_apuestas_endpoint(
    page: int = Query(1, ge=1, description="Número de página (>= 1)"),
    page_size: int = Query(20, ge=1, le=100, description="Cantidad de apuestas por página"),
    estado: Optional[EstadoApuesta] = Query(
        None,
        description="Filtrar por estado (pendiente, ganada, perdida, anulada).",
    ),
    fecha_desde: Optional[date] = Query(
        None,
        description="Fecha mínima de la apuesta (YYYY-MM-DD). Requiere que el modelo Apuesta tenga un campo de fecha.",
    ),
    fecha_hasta: Optional[date] = Query(
        None,
        description="Fecha máxima de la apuesta (YYYY-MM-DD).",
    ),
    partido_id: Optional[int] = Query(
        None,
        description="Filtrar por ID de partido.",
    ),
    current_user: Usuario = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Devuelve una lista paginada de apuestas del usuario autenticado.
    """
    try:
        total, apuestas = apuestas_service.obtener_historial_apuestas(
            db=db,
            page=page,
            page_size=page_size,
            usuario_id=current_user.id,
            estado=(estado.value if estado is not None else None),
            fecha_desde=fecha_desde,
            fecha_hasta=fecha_hasta,
            partido_id=partido_id,
        )

        total_pages = ceil(total / page_size) if total > 0 else 1

        return ApuestaHistorialResponse(
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
            has_next=page < total_pages,
            has_prev=page > 1,
            apuestas=apuestas,
        )
    except Exception as exc:
        logger.exception("Error al obtener historial de apuestas: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Error interno al obtener el historial de apuestas.",
        )


# ---------------------------------------------------------------------------
#  GET /apuestas/recomendar  -> recomendaciones reales del día operativo
# ---------------------------------------------------------------------------

@router.get(
    "/recomendar",
    response_model=List[ApuestaRecomendada],
    summary="Recomendación de apuestas",
    description="Devuelve una lista de apuestas recomendadas generadas por el motor de Fijini.ai.",
    response_description="Lista de apuestas recomendadas.",
)
async def recomendar_apuestas(
    cantidad: int = Query(
        2,
        ge=1,
        le=20,
        description="Cantidad de apuestas a recomendar.",
    ),
    min_probabilidad: float = Query(
        0.5,
        ge=0.0,
        le=1.0,
        description="Probabilidad mínima (0.0 - 1.0) para filtrar apuestas.",
    ),
    fecha_operativa: Optional[date] = Query(
        None,
        description=(
            "Fecha operativa (UTC) en formato YYYY-MM-DD. "
            "Por defecto usa la fecha actual en UTC."
        ),
    ),
    estricto_hoy: bool = Query(
        True,
        description=(
            "Debe permanecer en true. Por hardening, no se permite desactivar "
            "el filtro de mismo día operativo UTC."
        ),
    ),
    _current_user: Usuario = Depends(get_current_user),
) -> List[ApuestaRecomendada]:
    """
    Endpoint de recomendación de apuestas.

    - Delegamos en backend.services.apuestas_service.obtener_recomendaciones_apuestas.
    - Por hardening, solo devuelve partidos reales del día operativo UTC.
    """
    try:
        if not estricto_hoy:
            recommendation_guardrails_metrics.increment(
                "router_reject_estricto_hoy_false"
            )
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="estricto_hoy=false no está permitido en /apuestas/recomendar.",
            )

        operating_day = _resolve_operating_day(fecha_operativa)
        now_utc = datetime.now(timezone.utc)
        recomendaciones = apuestas_service.obtener_recomendaciones_apuestas(
            cantidad=cantidad,
            min_probabilidad=min_probabilidad,
            allow_simulated=PUBLIC_RECOMMENDATIONS_ALLOW_SIMULATED,
            operating_day=operating_day,
            require_real_partido=True,
            min_kickoff_utc=now_utc,
        )
        return recomendaciones
    except HTTPException:
        raise
    except ValueError as exc:
        # Parámetros inválidos o sin apuestas disponibles
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        )
    except Exception as exc:
        logger.exception(
            "Error al obtener recomendaciones desde apuestas_service: %s",
            exc,
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Error interno al generar recomendaciones de apuestas.",
        )

# ---------------------------------------------------------------------------
#  GET /apuestas/recomendar/categorizadas  -> recomendaciones por categoría
# ---------------------------------------------------------------------------

@router.get(
    "/recomendar/categorizadas",
    response_model=ApuestasRecomendadasCategorizadas,
    summary="Recomendación de apuestas categorizadas",
    description=(
        "Devuelve apuestas recomendadas clasificadas en Pro, Valor y Soñadoras "
        "según el perfil de riesgo y el valor esperado."
    ),
)
async def recomendar_apuestas_categorizadas(
    cantidad: int = Query(
        10,
        ge=1,
        le=50,
        description="Cantidad máxima total de apuestas a considerar.",
    ),
    min_probabilidad: float = Query(
        0.4,
        ge=0.0,
        le=1.0,
        description="Probabilidad mínima (0.0 - 1.0) para filtrar apuestas antes de clasificar.",
    ),
    fecha_operativa: Optional[date] = Query(
        None,
        description=(
            "Fecha operativa (UTC) en formato YYYY-MM-DD. "
            "Por defecto usa la fecha actual en UTC."
        ),
    ),
    estricto_hoy: bool = Query(
        True,
        description=(
            "Debe permanecer en true. Por hardening, no se permite desactivar "
            "el filtro de mismo día operativo UTC."
        ),
    ),
    _current_user: Usuario = Depends(get_current_user),
) -> ApuestasRecomendadasCategorizadas:
    try:
        if not estricto_hoy:
            recommendation_guardrails_metrics.increment(
                "router_reject_estricto_hoy_false"
            )
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="estricto_hoy=false no está permitido en /apuestas/recomendar/categorizadas.",
            )

        operating_day = _resolve_operating_day(fecha_operativa)
        now_utc = datetime.now(timezone.utc)
        data = apuestas_service.obtener_recomendaciones_categorizadas(
            cantidad=cantidad,
            min_probabilidad=min_probabilidad,
            allow_simulated=PUBLIC_RECOMMENDATIONS_ALLOW_SIMULATED,
            operating_day=operating_day,
            require_real_partido=True,
            min_kickoff_utc=now_utc,
        )
        return data
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        )
    except Exception as exc:
        logger.exception(
            "Error al obtener recomendaciones categorizadas desde apuestas_service: %s",
            exc,
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Error interno al generar recomendaciones de apuestas.",
        )

# ---------------------------------------------------------------------------
#  GET /apuestas/{id} – detalle de una apuesta
# ---------------------------------------------------------------------------

@router.get(
    "/{apuesta_id}",
    response_model=ApuestaResponse,
    summary="Obtener detalle de una apuesta",
    description="Devuelve la información completa de una apuesta por su ID.",
)
async def obtener_apuesta_endpoint(
    apuesta_id: int,
    current_user: Usuario = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        apuesta = apuestas_service.obtener_apuesta_por_id(db, apuesta_id)
        if not apuesta:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Apuesta no encontrada.",
            )
        if apuesta.usuario_id != current_user.id:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Apuesta no encontrada.",
            )
        return apuesta
    except HTTPException:
        # re-lanza la 404
        raise
    except Exception as exc:
        logger.exception("Error al obtener apuesta %s: %s", apuesta_id, exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Error interno al obtener la apuesta.",
        )

# ---------------------------------------------------------------------------
# PATCH /apuestas/{id} – actualizar estado
# ---------------------------------------------------------------------------

@router.patch(
    "/{apuesta_id}",
    response_model=ApuestaResponse,
    summary="Actualizar estado de una apuesta",
    description="Actualiza únicamente el estado de una apuesta (pendiente, ganada, perdida, anulada).",
)
async def actualizar_estado_apuesta_endpoint(
    apuesta_id: int,
    datos: ApuestaUpdateEstado,
    current_user: Usuario = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        apuesta = apuestas_service.actualizar_estado_apuesta(
            db=db,
            apuesta_id=apuesta_id,
            nuevo_estado=datos.estado.value,  # EstadoApuesta -> str
            usuario_id=current_user.id,
        )
        return apuesta
    except ValueError as exc:
        # Apuesta no existe
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        )
    except Exception as exc:
        logger.exception(
            "Error al actualizar estado de apuesta %s: %s", apuesta_id, exc
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Error interno al actualizar el estado de la apuesta.",
        )
