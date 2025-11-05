# backend/services/feature_builder.py
from typing import Dict, Any

def features_from_stats(stats: Dict[str, Any]) -> Dict[str, Any]:
    """
    Convierte el dict de estadisticas del partido (tal como lo guardaste en DB)
    a las features que usa el modelo. Asegurate de que las claves coincidan con
    'features_config.json'.
    """
    if not stats:
        raise ValueError("No hay estadísticas para construir features.")

    # Asegurate de mapear exactamente los nombres usados en FEATURES_CONFIG:
    return {
        "goles_local": stats.get("goles_local", 0),
        "goles_visitante": stats.get("goles_visitante", 0),
        "tiros_local": stats.get("tiros_local", 0),
        "tiros_visitante": stats.get("tiros_visitante", 0),
        "posesion_local": stats.get("posesion_local", 50),
        "posesion_visitante": stats.get("posesion_visitante", 50),
        "amarillas_local": stats.get("amarillas_local", 0),
        "amarillas_visitante": stats.get("amarillas_visitante", 0),
        # contexto mínimo. Agregá más si tu modelo los espera:
        "es_local": 1,
        "liga": stats.get("liga", 0) if isinstance(stats.get("liga"), (int, float)) else 0,
    }
