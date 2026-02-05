# backend/routers/analisis.py

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy.orm import Session
from typing import List, Optional
from datetime import datetime
import csv
import io
import logging

from backend import models, schemas
from backend.database import get_db
from backend.deps.auth import get_current_user, require_admin

router = APIRouter(
    prefix="/analisis",
    tags=["Analisis"],
    dependencies=[Depends(get_current_user)],
)
logger = logging.getLogger(__name__)

def _ensure_datetime(value: Optional[datetime]) -> datetime:
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            pass
    return datetime.utcnow()


def _safe_float(value: Optional[float], default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return float(default)

# ----------------------------------------------------------
# 📤 GET /analisis/exportar - Exportación CSV o JSON
# ----------------------------------------------------------

@router.get(
    "/exportar",
    responses={
        200: {
            "content": {"text/csv": {}, "application/json": {}},
            "description": "Exportación CSV o JSON",
        }
    },
)

def exportar_analisis(
    formato: str = Query("csv", regex="^(csv|json)$"),
    equipo: Optional[str] = None,
    fecha_desde: Optional[str] = None,
    fecha_hasta: Optional[str] = None,
    db: Session = Depends(get_db)
):
    """
    Exporta el historial de análisis en formato CSV o JSON.
    Maneja valores None de forma segura para evitar errores.
    """
    query = db.query(models.AnalisisIA)

    if equipo:
        query = query.filter(
            (models.AnalisisIA.equipo_local.contains(equipo)) |
            (models.AnalisisIA.equipo_visitante.contains(equipo))
        )

    if fecha_desde:
        try:
            fecha_desde_dt = datetime.strptime(fecha_desde, "%Y-%m-%d")
            query = query.filter(models.AnalisisIA.fecha_analisis >= fecha_desde_dt)
        except ValueError:
            raise HTTPException(
                status_code=400,
                detail="Formato de fecha_desde inválido. Use YYYY-MM-DD"
            )
    
    if fecha_hasta:
        try:
            fecha_hasta_dt = datetime.strptime(fecha_hasta, "%Y-%m-%d")
            query = query.filter(models.AnalisisIA.fecha_analisis <= fecha_hasta_dt)
        except ValueError:
            raise HTTPException(
                status_code=400,
                detail="Formato de fecha_hasta inválido. Use YYYY-MM-DD"
            )

    analisis_list = query.order_by(models.AnalisisIA.fecha_analisis.desc()).all()

    if not analisis_list:
        raise HTTPException(
            status_code=404,
            detail="No se encontraron análisis con los filtros proporcionados"
        )

    # --- Formato CSV ---
    if formato == "csv":
        output = io.StringIO()
        writer = csv.writer(output)

        writer.writerow([
            "ID", "Fecha", "Local", "Visitante",
            "Prob_Local", "Prob_Empate", "Prob_Visitante",
            "Confianza", "Kelly", "Recomendacion"
        ])

        for a in analisis_list:
            writer.writerow([
                a.id,
                _ensure_datetime(a.fecha_analisis).strftime("%Y-%m-%d %H:%M:%S"),
                a.equipo_local,
                a.equipo_visitante,
                f"{_safe_float(a.probabilidad_local):.2%}",
                f"{_safe_float(a.probabilidad_empate):.2%}",
                f"{_safe_float(a.probabilidad_visitante):.2%}",
                f"{_safe_float(a.confianza):.2%}",
                f"{_safe_float(a.kelly_stake):.2%}",
                a.recomendacion or ""
            ])

        output.seek(0)
        filename = f"fijini_analisis_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"

        return StreamingResponse(
            iter([output.getvalue()]),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f"attachment; filename={filename}"}
        )

    # --- Formato JSON ---
    else:
        data = [
            {
                "id": a.id,
                "fecha": _ensure_datetime(a.fecha_analisis).isoformat(),
                "local": a.equipo_local,
                "visitante": a.equipo_visitante,
                "probabilidades": {
                    "local": round(_safe_float(a.probabilidad_local), 4),
                    "empate": round(_safe_float(a.probabilidad_empate), 4),
                    "visitante": round(_safe_float(a.probabilidad_visitante), 4)
                },
                "confianza": round(_safe_float(a.confianza), 4),
                "kelly_stake": round(_safe_float(a.kelly_stake), 4),
                "recomendacion": a.recomendacion
            }
            for a in analisis_list
        ]

        return JSONResponse(content={
            "total": len(data),
            "filtros": {
                "equipo": equipo,
                "fecha_desde": fecha_desde,
                "fecha_hasta": fecha_hasta
            },
            "analisis": data
        })

# ----------------------------------------------------------
# 📜 GET /analisis/historial - Lista paginada
# ----------------------------------------------------------

@router.get("/historial", response_model=schemas.AnalisisHistorialResponse)
def obtener_historial(
    equipo: Optional[str] = None,
    fecha_desde: Optional[str] = None,
    fecha_hasta: Optional[str] = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=100),
    db: Session = Depends(get_db)
):
    """
    Obtiene el historial de análisis con filtros y paginación.
    Corrige posibles valores None para evitar errores de validación.
    """
    query = db.query(models.AnalisisIA)

    if equipo:
        query = query.filter(
            (models.AnalisisIA.equipo_local.contains(equipo)) |
            (models.AnalisisIA.equipo_visitante.contains(equipo))
        )

    if fecha_desde:
        try:
            fecha_desde_dt = datetime.strptime(fecha_desde, "%Y-%m-%d")
            query = query.filter(models.AnalisisIA.fecha_analisis >= fecha_desde_dt)
        except ValueError:
            raise HTTPException(
                status_code=400,
                detail="Formato de fecha_desde inválido. Use YYYY-MM-DD"
            )

    if fecha_hasta:
        try:
            fecha_hasta_dt = datetime.strptime(fecha_hasta, "%Y-%m-%d")
            query = query.filter(models.AnalisisIA.fecha_analisis <= fecha_hasta_dt)
        except ValueError:
            raise HTTPException(
                status_code=400,
                detail="Formato de fecha_hasta inválido. Use YYYY-MM-DD"
            )

    total = query.count()
    offset = (page - 1) * page_size
    total_pages = (total + page_size - 1) // page_size

    analisis_list = query.order_by(models.AnalisisIA.fecha_analisis.desc()) \
        .offset(offset) \
        .limit(page_size) \
        .all()

    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": total_pages,
        "has_next": page < total_pages,
        "has_prev": page > 1,
        "analisis": [
            {
                "id": a.id,
                "fecha": _ensure_datetime(a.fecha_analisis).isoformat(),
                "local": a.equipo_local,
                "visitante": a.equipo_visitante,
                "probabilidades": {
                    "local": _safe_float(a.probabilidad_local),
                    "empate": _safe_float(a.probabilidad_empate),
                    "visitante": _safe_float(a.probabilidad_visitante)
                },
                "confianza": _safe_float(a.confianza),
                "kelly_stake": _safe_float(a.kelly_stake),
                "recomendacion": a.recomendacion
            }
            for a in analisis_list
        ]
    }

# ----------------------------------------------------------
# 📊 GET /analisis/stats/resumen - Estadísticas globales
# ----------------------------------------------------------

@router.get("/stats/resumen")
def estadisticas_globales(db: Session = Depends(get_db)):
    """
    Obtiene estadísticas resumidas del sistema de análisis.
    
    Returns:
        Diccionario con métricas clave:
        - Total de análisis realizados
        - Confianza promedio
        - Kelly stake promedio
        - Distribución de recomendaciones
        - Top equipos analizados
    """
    total_analisis = db.query(models.AnalisisIA).count()
    
    if total_analisis == 0:
        return {
            "total_analisis": 0,
            "analisis_recientes": 0,
            "confianza_promedio": 0,
            "kelly_promedio": 0,
            "recomendaciones": {},
            "top_equipos": []
        }
    
    # Obtener análisis recientes (últimos 100)
    analisis_recientes = db.query(models.AnalisisIA)\
        .order_by(models.AnalisisIA.fecha_analisis.desc())\
        .limit(100)\
        .all()
    
    # Contar recomendaciones
    recomendaciones = {}
    equipos_count = {}
    
    for a in analisis_recientes:
        # Recomendaciones
        rec = a.recomendacion or "SIN_RECOMENDACION"
        recomendaciones[rec] = recomendaciones.get(rec, 0) + 1
        
        # Equipos más analizados
        equipos_count[a.equipo_local] = equipos_count.get(a.equipo_local, 0) + 1
        equipos_count[a.equipo_visitante] = equipos_count.get(a.equipo_visitante, 0) + 1

    # Top 10 equipos
    top_equipos = sorted(equipos_count.items(), key=lambda x: x[1], reverse=True)[:10]

    # Seguridad extra: evita división por cero si hubiera una condición de carrera
    if not analisis_recientes:
        return {
            "total_analisis": total_analisis,
            "analisis_recientes": 0,
            "confianza_promedio": 0,
            "kelly_promedio": 0,
            "recomendaciones": {},
            "top_equipos": [],
        }

    n_recientes = len(analisis_recientes)

    return {
        "total_analisis": total_analisis,
        "analisis_recientes": n_recientes,
        "confianza_promedio": round(
            sum(_safe_float(a.confianza) for a in analisis_recientes) / n_recientes,
            4,
        ),
        "kelly_promedio": round(
            sum(_safe_float(a.kelly_stake) for a in analisis_recientes) / n_recientes,
            4,
        ),
        "recomendaciones": recomendaciones,
        "top_equipos": [{"equipo": equipo, "analisis": count} for equipo, count in top_equipos],
    }

# ----------------------------------------------------------
# 🧹 DELETE /analisis/bulk - Eliminación múltiple
# ----------------------------------------------------------

@router.delete("/bulk", status_code=200, dependencies=[Depends(require_admin)])
def eliminar_analisis_masivo(
    ids: List[int],
    db: Session = Depends(get_db)
):
    """
    Elimina múltiples análisis de una vez.
    
    Args:
        ids: Lista de IDs a eliminar
        
    Returns:
        Diccionario con cantidad de registros eliminados
        
    Raises:
        HTTPException 400: Si la lista de IDs está vacía
    """
    if not ids:
        raise HTTPException(
            status_code=400,
            detail="Debes proporcionar al menos un ID para eliminar"
        )
    
    # Ejecutar eliminación batch
    deleted_count = db.query(models.AnalisisIA)\
        .filter(models.AnalisisIA.id.in_(ids))\
        .delete(synchronize_session=False)
    
    db.commit()
    
    logger.info(f"Eliminación masiva: {deleted_count} análisis eliminados de {len(ids)} solicitados")

    return {
        "eliminados": deleted_count,
        "ids_solicitados": len(ids),
        "ids": ids
    }

# ----------------------------------------------------------
# ✅ GET /analisis/{id} - Detalle completo
# ----------------------------------------------------------

@router.get("/{analisis_id}", response_model=schemas.AnalisisDetalle)
def obtener_analisis_detalle(
    analisis_id: int,
    db: Session = Depends(get_db)
):
    """
    Obtiene el detalle completo de un análisis específico.
    
    Args:
        analisis_id: ID único del análisis
        
    Returns:
        Detalles completos del análisis incluyendo información del partido
        
    Raises:
        HTTPException 404: Si el análisis no existe
    """
    analisis = db.query(models.AnalisisIA)\
        .filter(models.AnalisisIA.id == analisis_id)\
        .first()

    if not analisis:
        raise HTTPException(
            status_code=404,
            detail=f"Análisis con ID {analisis_id} no encontrado"
        )

    # Buscar partido asociado (puede ser None si no existe relación)
    partido = db.query(models.Partido)\
        .filter(models.Partido.id == analisis.partido_id)\
        .first()

    # Construir detalles del partido de forma segura
    partido_detalles = None
    if partido:
        partido_detalles = {
            "liga": partido.liga,
            "fecha_partido": _ensure_datetime(partido.fecha) if partido.fecha else None,
            "estadisticas": partido.estadisticas
        }

    return {
        "id": analisis.id,
        "partido_id": analisis.partido_id,
        "equipo_local": analisis.equipo_local,
        "equipo_visitante": analisis.equipo_visitante,
        "fecha_analisis": _ensure_datetime(analisis.fecha_analisis),
        "probabilidad_local": _safe_float(analisis.probabilidad_local),
        "probabilidad_empate": _safe_float(analisis.probabilidad_empate),
        "probabilidad_visitante": _safe_float(analisis.probabilidad_visitante),
        "confianza": _safe_float(analisis.confianza),
        "kelly_stake": _safe_float(analisis.kelly_stake),
        "recomendacion": analisis.recomendacion,
        "partido_detalles": partido_detalles
    }

# ----------------------------------------------------------
# 🗑️ DELETE /analisis/{id} - Eliminación individual
# ----------------------------------------------------------

@router.delete("/{analisis_id}", status_code=204, dependencies=[Depends(require_admin)])
def eliminar_analisis(
    analisis_id: int,
    db: Session = Depends(get_db)
):
    """
    Elimina un análisis específico del historial.
    
    Args:
        analisis_id: ID del análisis a eliminar
        
    Returns:
        204 No Content si se eliminó correctamente
        
    Raises:
        HTTPException 404: Si el análisis no existe
    """
    analisis = db.query(models.AnalisisIA)\
        .filter(models.AnalisisIA.id == analisis_id)\
        .first()

    if not analisis:
        raise HTTPException(
            status_code=404,
            detail=f"Análisis {analisis_id} no encontrado"
        )

    # Log para auditoría
    logger.info(
        f"Eliminando análisis {analisis_id}: "
        f"{analisis.equipo_local} vs {analisis.equipo_visitante} "
        f"(Fecha: {analisis.fecha_analisis})"
    )

    db.delete(analisis)
    db.commit()
    
    return Response(status_code=204)
