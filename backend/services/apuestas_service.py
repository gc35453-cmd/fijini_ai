# backend/services/apuestas_service.py

from __future__ import annotations

import logging
from typing import Any, Dict, List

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
