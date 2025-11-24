# backend/routers/apuestas.py
from typing import List, Optional, Callable

import logging
from fastapi import APIRouter, HTTPException, Query
from backend.schemas import ApuestaRecomendada

router = APIRouter(prefix="/apuestas", tags=["Apuestas"])
logger = logging.getLogger(__name__)

# ==============================
#  MODO REAL (CUANDO EXISTA)
# ==============================

# Intentamos importar un service real que use APIs/modelos.
# Si no existe todavía, se deja en None y el endpoint devolverá 503.
obtener_recomendaciones_apuestas: Optional[
    Callable[[int, float], List[ApuestaRecomendada]]
] = None

try:
    # Importamos el service real que usa APIs/modelos:
    # def obtener_recomendaciones_apuestas(
    #     cantidad: int, min_probabilidad: float
    # ) -> List[ApuestaRecomendada]
    from backend.services.apuestas_service import (  # type: ignore
        obtener_recomendaciones_apuestas as _obtener_recomendaciones_apuestas,
    )

    obtener_recomendaciones_apuestas = _obtener_recomendaciones_apuestas
    logger.info("apuestas_service.detectado: se usarán recomendaciones REALES cuando sea posible.")
except ImportError:
    obtener_recomendaciones_apuestas = None
    logger.warning(
        "backend.services.apuestas_service no encontrado. "
        "El endpoint /apuestas/recomendar devolverá 503 hasta que exista el service."
    )


# ==========================
#  ENDPOINT DE RECOMENDACIÓN
# ==========================

@router.get(
    "/recomendar",
    response_model=List[ApuestaRecomendada],
    summary="Recomendación de apuestas",
    description="Devuelve una lista de apuestas recomendadas generadas por el motor de Fijini.ai.",
    response_description="Lista de apuestas recomendadas.",
    tags=["Apuestas"],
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
) -> List[ApuestaRecomendada]:
   """
   Endpoint de recomendación de apuestas.
   
   Modo de funcionamiento:
   - Delegamos en backend.services.apuestas_service.obtener_recomendaciones_apuestas.
   - Si el service no está disponible, devolvemos 503.
   - Si el service falla al generar recomendaciones, devolvemos 500.
   """
   
   
    # 1) Si el service NO está disponible → 503
   if obtener_recomendaciones_apuestas is None:
       logger.error(
            "Intento de uso de /apuestas/recomendar pero apuestas_service no está disponible."
       )
       raise HTTPException(
            status_code=503,
            detail="Servicio de recomendaciones de apuestas no disponible. Inténtalo más tarde.",
       )

    # 2) Llamar al service y manejar errores
   try:
            recomendaciones = obtener_recomendaciones_apuestas(
            cantidad=cantidad,
            min_probabilidad=min_probabilidad,
    
        )
   except Exception as exc:
       logger.exception(
            "Error al obtener recomendaciones desde apuestas_service: %s", exc
       )
       raise HTTPException(
            status_code=500,
            detail="Error interno al generar recomendaciones de apuestas.",
       )

    # 3) Si el service decidió devolver lista vacía, simplemente la retornamos
   return recomendaciones