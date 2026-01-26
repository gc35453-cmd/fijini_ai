# backend/services/feature_builder.py
from typing import Any, Dict


def _value(source: Dict[str, Any], *keys: str, default: float = 0.0) -> float:
    for key in keys:
        if key in source and isinstance(source[key], (int, float)):
            return float(source[key])
    return float(default)


def features_from_stats(stats_local: Dict[str, Any], stats_visitante: Dict[str, Any]) -> Dict[str, Any]:
    """Normaliza estadísticas locales y visitantes al formato requerido por el modelo."""

    if not stats_local and not stats_visitante:
        raise ValueError("No hay estadísticas suficientes para construir features.")
    liga_id = stats_local.get("liga_id")
    if liga_id is None:
        raise ValueError("Falta liga_id en stats_local (contrato: liga_id obligatorio para inferencia).")
    return {
        "goles_local": _value(stats_local, "goles_promedio", "goles", default=0.0),
        "goles_visitante": _value(stats_visitante, "goles_promedio", "goles", default=0.0),
        "tiros_local": _value(stats_local, "tiros_promedio", "tiros", default=0.0),
        "tiros_visitante": _value(stats_visitante, "tiros_promedio", "tiros", default=0.0),
        "posesion_local": _value(stats_local, "posesion", default=50.0),
        "posesion_visitante": _value(stats_visitante, "posesion", default=50.0),
        "amarillas_local": _value(stats_local, "amarillas", "tarjetas_amarillas", default=0.0),
        "amarillas_visitante": _value(stats_visitante, "amarillas", "tarjetas_amarillas", default=0.0),
        "es_local": 1.0,
        "liga": float(liga_id)
    }
