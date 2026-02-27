# backend/routers/system.py

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session
from datetime import datetime, timezone
import logging

from backend.database import get_db
from backend import models
from backend.deps.auth import require_admin
from backend.services import recommendation_guardrails_metrics
from backend.utils import ensure_datetime

router = APIRouter(prefix="/system", tags=["System"])
logger = logging.getLogger(__name__)

# ----------------------------------------------------------
# 🏥 GET /system/health - Health Check
# ----------------------------------------------------------

@router.get("/health")
def health_check(db: Session = Depends(get_db)):
    """
    Verifica que todos los sistemas estén operativos.
    
    Returns:
        Diccionario con estado de cada componente:
        - status: "ok" o "degraded"
        - version: Versión del sistema
        - database: Estado de la BD
        - analysis: Estado del servicio de análisis (modelo B2)
        - timestamp: Marca de tiempo ISO

    Example Response:
        {
            "status": "ok",
            "version": "2.0.0",
            "database": "connected",
            "analysis": "operational",
            "timestamp": "2025-11-02T15:30:00.123456"
        }
    """
    # Test conexión a base de datos
    try:
        db.execute(text("SELECT 1"))
        db_status = "connected"
        db_info = "ok"
    except Exception as e:
        db_status = "error"
        db_info = "No se pudo conectar a la base de datos"
        logger.error("Database health check failed: %s", e)

    # Verificar tabla de análisis existe
    try:
        count = db.query(models.AnalisisIA).count()
        analysis_status = "operational"
        analysis_info = f"{count} análisis en sistema"
    except Exception as e:
        analysis_status = "error"
        analysis_info = "Error al consultar análisis"
        logger.error("Analysis health check failed: %s", e)

    # Determinar estado general
    overall_status = "ok" if (db_status == "connected" and analysis_status == "operational") else "degraded"

    return {
        "status": overall_status,
        "version": "2.0.0",
        "database": {
            "status": db_status,
            "info": db_info,
        },
        "analysis": {
            "status": analysis_status,
            "info": analysis_info,
        },
        # Alias temporal para backward compatibility (eliminar en próximo release)
        "ai_engine": {
            "status": analysis_status,
            "info": analysis_info,
        },
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


# ----------------------------------------------------------
# 📊 GET /system/info - Información del sistema
# ----------------------------------------------------------

@router.get("/info")
def system_info(db: Session = Depends(get_db)):
    """
    Obtiene información general del sistema.
    
    Returns:
        Información sobre tablas, registros y configuración
    """
    try:
        # Contar registros en tablas principales
        total_analisis = db.query(models.AnalisisIA).count()
        
        # Intentar contar otras tablas (si existen)
        try:
            total_partidos = db.query(models.Partido).count()
        except Exception:
            total_partidos = 0

        try:
            total_usuarios = db.query(models.Usuario).count()
        except Exception:
            total_usuarios = 0
        
        # Análisis más reciente
        ultimo_analisis = db.query(models.AnalisisIA)\
            .order_by(models.AnalisisIA.fecha_analisis.desc())\
            .first()

        ultimo_analisis_info = None
        if ultimo_analisis:
            ultimo_analisis_info = {
                "fecha": ensure_datetime(ultimo_analisis.fecha_analisis).isoformat(),
                "partido": f"{ultimo_analisis.equipo_local} vs {ultimo_analisis.equipo_visitante}"
            }
        
        return {
            "sistema": "Fijini.ai",
            "version": "2.0.0",
            "descripcion": "IA predictiva para análisis deportivo",
            "estadisticas": {
                "analisis_realizados": total_analisis,
                "partidos_registrados": total_partidos,
                "usuarios": total_usuarios,
                "guardrails_recomendaciones": recommendation_guardrails_metrics.snapshot(),
            },
            "ultimo_analisis": ultimo_analisis_info,
            "timestamp": datetime.now(timezone.utc).isoformat()
        }
    
    except Exception as e:
        logger.error("Error obteniendo info del sistema: %s", e)
        raise HTTPException(
            status_code=500,
            detail="No se pudo obtener información del sistema",
        )


# ----------------------------------------------------------
# 🔧 GET /system/db/tables - Lista de tablas
# ----------------------------------------------------------

@router.get("/db/tables")
def list_tables(
    _: models.Usuario = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """
    Lista todas las tablas de la base de datos.
    
    Returns:
        Lista de tablas y sus registros
    """
    try:
        # Para SQLite, consultar tabla de metadatos
        result = db.execute(
            text("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name;")
        )
        tables = [row[0] for row in result]
        
        # Contar registros por tabla
        table_info = []
        for table in tables:
            try:
                # IMPORTANTE: también usar text() aquí
                safe_table = table.replace('"', '""')
                count_result = db.execute(text(f'SELECT COUNT(*) FROM "{safe_table}"'))
                count = count_result.scalar() or 0

                table_info.append({
                    "table": table,
                    "registros": count
                })
            except Exception as e:
                logger.error(f"Error contando registros de {table}: {e}")
                table_info.append({
                    "table": table,
                    "registros": "N/A"
                })
        
        return {
            "total_tablas": len(tables),
            "tablas": table_info
        }
    
    except Exception as e:
        logger.error(f"Error listando tablas: {e}")
        return {
            "error": "No se pudieron listar las tablas",
            "detalle": "Error interno del sistema"
        }


@router.get("/guardrails/metrics")
def recommendation_guardrails_metrics_endpoint(
    _: models.Usuario = Depends(require_admin),
):
    return {
        "counters": recommendation_guardrails_metrics.snapshot(),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
