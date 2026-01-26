import sys
from pathlib import Path
import json
import uuid
from datetime import datetime

import pandas as pd
import pytest

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.append(str(BASE_DIR))

from backend.database import get_db
from backend import models
from backend.services import dataset_service, feature_builder


# ----------------- Helpers para poblar la DB ----------------- #

def _insert_partido_con_stats(db, gl: int, gv: int, match_id: str, liga: str = "Liga Test DS"):
    
    unique_match_id = f"{match_id}-{uuid.uuid4().hex[:8]}"

    stats_local = {
        "goals": gl,
        "shots_on_goal": 5,
        "ball_possession": 60,
        "yellow_cards": 1,
    }
    stats_visitante = {
        "goals": gv,
        "shots_on_goal": 4,
        "ball_possession": 40,
        "yellow_cards": 2,
    }

    p = models.Partido(
        match_id=unique_match_id,
        equipo_local="Local DS",
        equipo_visitante="Visitante DS",
        fecha=datetime(2025, 12, 31, 21, 0, 0),
        liga=liga,
        stats_local=json.dumps(stats_local),
        stats_visitante=json.dumps(stats_visitante),
    )
    db.add(p)
    db.commit()
    db.refresh(p)
    return p


# ----------------- Tests dataset_service ----------------- #

def test_construir_dataset_csv_genera_csv_y_features(tmp_path):
    """
    construir_dataset_csv debe:
    - Leer partidos desde la DB con stats_local/stats_visitante
    - Generar un CSV balanceado
    - Crear un JSON de features
    """

    db = next(get_db())

    # Creamos 3 partidos: local gana, empate, visitante gana (para tener las 3 clases)
    _insert_partido_con_stats(db, gl=2, gv=0, match_id="DS-LOCAL")
    _insert_partido_con_stats(db, gl=1, gv=1, match_id="DS-EMPATE")
    _insert_partido_con_stats(db, gl=0, gv=2, match_id="DS-VISITANTE")

    csv_path = tmp_path / "historical_data.csv"
    features_cfg_path = tmp_path / "features_config_ds.json"

    out_path = dataset_service.construir_dataset_csv(
        db=db,
        csv_path=str(csv_path),
        features_cfg_path=str(features_cfg_path),
    )

    db.close()

    # CSV existe y tiene contenido
    assert Path(out_path).exists()
    df = pd.read_csv(out_path)
    assert len(df) >= 3

    # Columnas mínimas que esperamos (según _feature_row_from_match)
    columnas_esperadas = {
        "goles_local",
        "goles_visitante",
        "tiros_local",
        "tiros_visitante",
        "posesion_local",
        "posesion_visitante",
        "amarillas_local",
        "amarillas_visitante",
        "es_local",
        "liga",
        "resultado",
    }
    assert columnas_esperadas.issubset(set(df.columns))

    # Config de features también debe existir
    assert features_cfg_path.exists()
    features_cfg = json.loads(features_cfg_path.read_text(encoding="utf-8"))
    assert "features" in features_cfg
    assert "resultado" not in features_cfg["features"]


# ----------------- Tests feature_builder ----------------- #

def test_features_from_stats_mapea_valores_correctamente():
    """
    features_from_stats debe:
    - Preferir 'goles_promedio' sobre 'goles'
    - Preferir 'tiros_promedio' sobre 'tiros'
    - Usar 'posesion' con defaults 50/50
    - Usar 'amarillas' / 'tarjetas_amarillas'
    - Mapear 'liga_id' a 'liga'
    """

    stats_local = {
        "goles_promedio": 2.0,
        "goles": 999,  # no debería usarse
        "tiros": 9.0,  # se usará si no hay 'tiros_promedio'
        "posesion": 60.0,
        "tarjetas_amarillas": 2,
        "liga_id": 128,
    }

    stats_visitante = {
        "goles": 1.0,
        "tiros_promedio": 7.0,
        "posesion": 40.0,
        "amarillas": 1,
    }

    feats = feature_builder.features_from_stats(stats_local, stats_visitante)

    # Claves esperadas
    expected_keys = {
        "goles_local",
        "goles_visitante",
        "tiros_local",
        "tiros_visitante",
        "posesion_local",
        "posesion_visitante",
        "amarillas_local",
        "amarillas_visitante",
        "es_local",
        "liga",
    }
    assert expected_keys == set(feats.keys())

    # Valores mapeados correctamente
    assert feats["goles_local"] == pytest.approx(2.0)      # viene de 'goles_promedio'
    assert feats["goles_visitante"] == pytest.approx(1.0)  # viene de 'goles'
    assert feats["tiros_local"] == pytest.approx(9.0)      # sin 'tiros_promedio', usa 'tiros'
    assert feats["tiros_visitante"] == pytest.approx(7.0)  # viene de 'tiros_promedio'
    assert feats["posesion_local"] == pytest.approx(60.0)
    assert feats["posesion_visitante"] == pytest.approx(40.0)
    assert feats["amarillas_local"] == pytest.approx(2.0)  # tarjetas_amarillas
    assert feats["amarillas_visitante"] == pytest.approx(1.0)  # amarillas
    assert feats["es_local"] == pytest.approx(1.0)
    assert feats["liga"] == pytest.approx(128.0)

def test_features_from_stats_falla_si_falta_liga_id():
    """
    Contrato I-009:
    - Inferencia debe exigir liga_id (alineado con training)
    - Si falta, debe fallar (fail-fast) en vez de usar default 0
    """
    stats_local = {
        "goles_promedio": 2.0,
        "tiros": 9.0,
        "posesion": 60.0,
        "tarjetas_amarillas": 2,
        # liga_id INTENCIONALMENTE ausente
    }

    stats_visitante = {
        "goles": 1.0,
        "tiros_promedio": 7.0,
        "posesion": 40.0,
        "amarillas": 1,
    }

    with pytest.raises(ValueError) as exc:
        feature_builder.features_from_stats(stats_local, stats_visitante)

    assert "liga_id" in str(exc.value)
