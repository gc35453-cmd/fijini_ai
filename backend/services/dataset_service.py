import json
import json
import logging
from typing import Any, Dict, List

import pandas as pd
from sqlalchemy.orm import Session

from backend import models

log = logging.getLogger(__name__)

FEATURES_ORDER = [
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
]

def _feature_row_from_match(m: models.Partido, stats_local: Dict[str, Any], stats_visitante: Dict[str, Any]) -> Dict[str, Any]:
    """Convierte un partido en una fila del dataset usando stats_local y stats_visitante."""
    gl = stats_local.get("goals", 0)
    gv = stats_visitante.get("goals", 0)
    liga_id = getattr(m, "liga_id", None) or stats_local.get("liga_id")
    if liga_id is None:
        raise RuntimeError(
            f"Partido {getattr(m, 'id', 'desconocido')} sin liga_id (no se puede entrenar consistentemente)."
        )

    row = {
        "goles_local": gl,
        "goles_visitante": gv,
        "tiros_local": stats_local.get("shots_on_goal", 0),
        "tiros_visitante": stats_visitante.get("shots_on_goal", 0),
        "posesion_local": stats_local.get("ball_possession", 50),
        "posesion_visitante": stats_visitante.get("ball_possession", 50),
        "amarillas_local": stats_local.get("yellow_cards", 0),
        "amarillas_visitante": stats_visitante.get("yellow_cards", 0),
        "es_local": 1,
        "liga": int(liga_id),
        "resultado": _encode_resultado(gl, gv)
    }
    return row


def _encode_resultado(gl: int, gv: int) -> int:
    """Codifica el resultado: 0=local gana, 1=empate, 2=visitante gana."""
    if gl > gv:
        return 0
    elif gl == gv:
        return 1
    else:
        return 2


def construir_dataset_csv(db: Session, csv_path: str, features_cfg_path: str) -> str:
    """
    Lee partidos y estadísticas desde DB, construye un dataframe y exporta CSV.
    Adaptado para models.Partido con stats_local y stats_visitante (JSON en texto).
    """
    partidos = db.query(models.Partido).all()
    rows: List[Dict[str, Any]] = []
    total = len(partidos)
    skipped_no_stats = 0
    skipped_exc = 0
    exc_samples: List[str] = []

    for p in partidos:
        try:
            stats_local = json.loads(p.stats_local or "{}")
            stats_visitante = json.loads(p.stats_visitante or "{}")

            # Saltar partidos sin datos
            if not stats_local or not stats_visitante:
                skipped_no_stats += 1
                continue

            rows.append(_feature_row_from_match(p, stats_local, stats_visitante))

        except Exception as e:
            skipped_exc += 1
            if len(exc_samples) < 5:
                exc_samples.append(f"{getattr(p, 'id', '??')}: {e}")
            log.warning(f"Partido {getattr(p, 'id', '??')} omitido: {e}")

    if not rows:
        raise RuntimeError(
            "No hay datos suficientes para construir el dataset. "
            f"total={total} skipped_no_stats={skipped_no_stats} skipped_exc={skipped_exc} "
            f"exc_samples={exc_samples}"
        )

    df = pd.DataFrame(rows)

    # (Opcional) balanceo simple por clase
    min_class = df["resultado"].value_counts().min()
    df_bal = pd.concat([
        df[df["resultado"] == 0].sample(min_class, replace=False, random_state=42),
        df[df["resultado"] == 1].sample(min_class, replace=False, random_state=42),
        df[df["resultado"] == 2].sample(min_class, replace=False, random_state=42),
    ])

    # Guardar lista de features (sin el target)
    features = list(FEATURES_ORDER)
    missing = [f for f in features if f not in df_bal.columns]
    extras = [c for c in df_bal.columns if c not in set(features + ["resultado"])]
    if missing:
        raise RuntimeError(f"Dataset inválido: faltan features {missing}.")
    if extras:
        raise RuntimeError(f"Dataset inválido: sobran columnas no esperadas {extras}.")
    # Fail-fast: todas las features deben ser numéricas
    obj_cols = df_bal[features].select_dtypes(include=["object"]).columns.tolist()
    if obj_cols:
        raise RuntimeError(f"Dataset inválido: features no numéricas (object) {obj_cols}.")
    # Reordenar columnas exactamente según contrato
    df_bal = df_bal[features + ["resultado"]]

    with open(features_cfg_path, "w", encoding="utf-8") as f:
        json.dump({"features": features}, f, ensure_ascii=False, indent=2)

    df_bal.to_csv(csv_path, index=False)
    log.info(f"✅ Dataset generado con {len(df_bal)} registros.")
    return csv_path
