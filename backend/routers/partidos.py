# backend/routers/partidos.py
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from datetime import datetime
from backend.database import get_db
from backend.models import Partido
from backend.schemas import PartidoAnalisisRequest, PartidoAnalisisResponse
from backend.ai_engine import analizar_partido_real
from backend.services.analisis_service import guardar_analisis_en_db
from backend.services.feature_builder import features_from_stats

router = APIRouter(prefix="/partidos", tags=["Partidos"])

@router.post("/analizar", response_model=PartidoAnalisisResponse)
def analizar_partido_endpoint(data: PartidoAnalisisRequest, db: Session = Depends(get_db)):
    """
    Analiza un partido entre dos equipos usando el modelo de IA real (XGBoost).
    Si el modelo no está disponible, usa el simulador como fallback.
    Guarda automáticamente el resultado en la base de datos.
    """
    try:
        # Buscar partido en la base si existe
        partido = (
            db.query(Partido)
            .filter(Partido.equipo_local == data.equipo_local)
            .filter(Partido.equipo_visitante == data.equipo_visitante)
            .first()
        )

        if partido and partido.estadisticas:
            # Si existe en DB, usar estadísticas guardadas
            stats = partido.estadisticas
        else:
            # Si no está en DB, usar datos simulados (mínimos)
            stats = {
                "goles_local": 0,
                "goles_visitante": 0,
                "tiros_local": 0,
                "tiros_visitante": 0,
                "posesion_local": 50,
                "posesion_visitante": 50,
                "amarillas_local": 0,
                "amarillas_visitante": 0,
                "liga": "SinDatos"
            }

        # Construir features
        features = features_from_stats(stats)

        # Ejecutar análisis real con IA (si ML_ENABLED=true)
        resultado = analizar_partido_real(features)

        # Guardar resultado
        guardar_analisis_en_db(data.equipo_local, data.equipo_visitante, resultado)

        return {
            "equipo_local": data.equipo_local,
            "equipo_visitante": data.equipo_visitante,
            "prediccion": resultado,
            "confianza": resultado.get("confianza", 0.0),
            "timestamp": datetime.now()
        }

    except FileNotFoundError:
        raise HTTPException(
            status_code=500,
            detail="El modelo IA no se encontró. Ejecutá 'python scripts/train_model.py' antes de analizar."
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=f"Error en datos del partido: {e}")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error interno en el análisis: {e}")
