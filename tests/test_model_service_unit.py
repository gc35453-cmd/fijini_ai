import sys
from pathlib import Path
import json

import numpy as np
import pytest
import joblib

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.append(str(BASE_DIR))

from backend.services import model_service  # backend/services/model_service.py


class DummyModel:
    """
    Modelo dummy que emula un XGBoost / sklearn con predict_proba.
    Devuelve siempre [0.7, 0.2, 0.1] para (local, empate, visitante).
    """

    def predict_proba(self, X):
        return np.tile(np.array([[0.7, 0.2, 0.1]]), (len(X), 1))


def test_load_model_lee_joblib_y_features(tmp_path, monkeypatch):
    """
    load_model debe:
    - Cargar un modelo desde MODEL_PATH
    - Cargar la lista de features desde FEATURES_CFG
    - Devolver (modelo, features)
    """

    # Creamos modelo y archivo joblib
    fake_model_path = tmp_path / "modelo_xgboost_dummy.joblib"
    joblib.dump(DummyModel(), fake_model_path)

    # Archivo de config de features
    fake_features_cfg = tmp_path / "features_config.json"
    features = ["goles_local", "goles_visitante", "posesion_local"]
    with open(fake_features_cfg, "w", encoding="utf-8") as f:
        json.dump({"features": features}, f)

    # Parcheamos rutas y cache interno
    monkeypatch.setattr(model_service, "MODEL_PATH", str(fake_model_path), raising=False)
    monkeypatch.setattr(model_service, "FEATURES_CFG", str(fake_features_cfg), raising=False)
    monkeypatch.setattr(model_service, "_model", None, raising=False)
    monkeypatch.setattr(model_service, "_features", None, raising=False)

    model, loaded_features = model_service.load_model()

    assert isinstance(model, DummyModel)
    assert loaded_features == features


def test_predict_proba_from_dict_devuelve_dict_con_claves_correctas(tmp_path, monkeypatch):
    """
    predict_proba_from_dict debe:
    - Usar load_model (modelo + features)
    - Construir un DataFrame con las columnas esperadas
    - Devolver un dict {"local", "empate", "visitante"} con floats
    """

    # Reutilizamos lógica del test anterior para preparar modelo + features
    fake_model_path = tmp_path / "modelo_xgboost_dummy.joblib"
    joblib.dump(DummyModel(), fake_model_path)

    fake_features_cfg = tmp_path / "features_config.json"
    features = ["goles_local", "goles_visitante", "posesion_local"]
    with open(fake_features_cfg, "w", encoding="utf-8") as f:
        json.dump({"features": features}, f)

    monkeypatch.setattr(model_service, "MODEL_PATH", str(fake_model_path), raising=False)
    monkeypatch.setattr(model_service, "FEATURES_CFG", str(fake_features_cfg), raising=False)
    monkeypatch.setattr(model_service, "_model", None, raising=False)
    monkeypatch.setattr(model_service, "_features", None, raising=False)

    feature_dict = {
        "goles_local": 2.0,
        "goles_visitante": 1.0,
        "posesion_local": 55.0,
        # si falta alguna feature, model_service la rellena con 0
    }

    proba = model_service.predict_proba_from_dict(feature_dict)

    assert set(proba.keys()) == {"local", "empate", "visitante"}
    assert proba["local"] == pytest.approx(0.7)
    assert proba["empate"] == pytest.approx(0.2)
    assert proba["visitante"] == pytest.approx(0.1)
    assert pytest.approx(sum(proba.values()), rel=1e-6) == 1.0
