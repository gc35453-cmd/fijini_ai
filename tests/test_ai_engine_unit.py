import sys
from pathlib import Path
from datetime import datetime

import pytest

# Asegurar que 'backend/' esté en el path
BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.append(str(BASE_DIR))

from backend import ai_engine  # backend/ai_engine.py


def test_analizar_partido_real_sin_ml_usa_fallback_simulado(monkeypatch):
    """
    Si ML_ENABLED == False, analizar_partido_real debe usar SOLO el modo simulado.
    Es decir, NO debe llamar a predict_proba_from_dict y debe respetar la predicción base.
    """

    # Forzamos ML desactivado
    monkeypatch.setattr(ai_engine, "ML_ENABLED", False, raising=False)

    # Si se llegara a llamar, reventamos el test
    def fake_predict_proba(_):
        raise AssertionError("predict_proba_from_dict NO debería llamarse cuando ML_ENABLED=False")

    monkeypatch.setattr(ai_engine, "predict_proba_from_dict", fake_predict_proba, raising=False)

    features = {
        "equipo_local": "River",
        "equipo_visitante": "Boca",
    }

    contexto = {
        "equipo_local": "River",
        "equipo_visitante": "Boca",
    }

    result = ai_engine.analizar_partido_real(features, contexto=contexto)

    # Debe tener la estructura del modo simulado base
    assert result["prediccion"]["win_prob_local"] == pytest.approx(0.61)
    assert result["prediccion"]["draw_prob"] == pytest.approx(0.22)
    assert result["prediccion"]["win_prob_visitante"] == pytest.approx(0.17)
    assert "recomendacion" in result["prediccion"]

    # Debe tener timestamp en formato ISO
    assert "timestamp" in result
    assert isinstance(result["timestamp"], str)


def test_analizar_partido_real_con_ml_actualiza_prediccion_y_confianza(monkeypatch):
    """
    Si ML_ENABLED == True, analizar_partido_real debe:
    - Llamar a predict_proba_from_dict
    - Actualizar las probabilidades en 'prediccion'
    - Actualizar 'confianza' con el máximo de las probs
    - Respetar stats_local y stats_visitante del contexto
    - Respetar un timestamp pasado en el contexto
    """

    monkeypatch.setattr(ai_engine, "ML_ENABLED", True, raising=False)

    # Fake de predict_proba_from_dict
    def fake_predict_proba_from_dict(features_dict):
        assert "feature_x" in features_dict  # simple verificación
        # 0: local, 1: empate, 2: visitante
        return {"local": 0.5, "empate": 0.3, "visitante": 0.2}

    monkeypatch.setattr(ai_engine, "predict_proba_from_dict", fake_predict_proba_from_dict, raising=False)

    features = {
        "equipo_local": "River",
        "equipo_visitante": "Boca",
        "feature_x": 1.23,
    }

    ts = datetime(2025, 1, 1, 12, 0, 0)
    stats_local_ctx = {
        "goles_promedio": 2.0,
        "tiros_promedio": 10.0,
        "posesion": 60.0,
        "amarillas": 1,
    }
    stats_visitante_ctx = {
        "goles_promedio": 1.0,
        "tiros_promedio": 7.0,
        "posesion": 40.0,
        "amarillas": 2,
    }

    contexto = {
        "equipo_local": "River",
        "equipo_visitante": "Boca",
        "stats_local": stats_local_ctx,
        "stats_visitante": stats_visitante_ctx,
        "timestamp": ts,
    }

    result = ai_engine.analizar_partido_real(features, contexto=contexto)

    # Predicciones actualizadas según fake_predict_proba
    assert result["prediccion"]["win_prob_local"] == pytest.approx(0.5)
    assert result["prediccion"]["draw_prob"] == pytest.approx(0.3)
    assert result["prediccion"]["win_prob_visitante"] == pytest.approx(0.2)

    # Confianza = max(probs)
    assert result["confianza"] == pytest.approx(0.5)

    # Recomendación coherente (máxima prob = local)
    assert result["prediccion"]["recomendacion"] in ("Victoria local", "Gana River")

    # Stats deben ser EXACTAMENTE las del contexto
    assert result["stats_local"] == stats_local_ctx
    assert result["stats_visitante"] == stats_visitante_ctx

    # El timestamp debe usar el del contexto, en ISO
    assert result["timestamp"].startswith("2025-01-01T12:00:00")
