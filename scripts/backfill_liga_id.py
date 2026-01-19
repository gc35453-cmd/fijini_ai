import os
import sys
import json
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]

def _load_env_file(path: Path) -> None:
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        v = v.strip().strip('"').strip("'")
        os.environ.setdefault(k, v)

_load_env_file(ROOT_DIR / ".env")
sys.path.append(str(ROOT_DIR))

from backend.database import SessionLocal  # noqa: E402
from backend import models  # noqa: E402

def main():
    liga_name = os.getenv("SIM_LIGA_NAME", "Liga Profesional (Simulada)")
    liga_id_raw = os.getenv("SIM_LIGA_ID")
    if not liga_id_raw:
        raise RuntimeError("Falta SIM_LIGA_ID en .env (ej: SIM_LIGA_ID=128)")

    liga_id = int(liga_id_raw)

    db = SessionLocal()
    try:
        partidos = db.query(models.Partido).all()

        total = 0
        updated = 0
        skipped_no_stats = 0
        skipped_other_liga = 0

        for p in partidos:
            total += 1

            stats_local = json.loads(p.stats_local or "{}")
            stats_visitante = json.loads(p.stats_visitante or "{}")

            if not stats_local or not stats_visitante:
                skipped_no_stats += 1
                continue

            # Solo backfill a la liga simulada (fail-fast por contrato)
            p_liga_name = getattr(p, "liga", None)
            if p_liga_name != liga_name:
                skipped_other_liga += 1
                continue

            if stats_local.get("liga_id") is None:
                stats_local["liga_id"] = liga_id
                p.stats_local = json.dumps(stats_local, ensure_ascii=False)
                updated += 1

            if stats_visitante.get("liga_id") is None:
                stats_visitante["liga_id"] = liga_id
                p.stats_visitante = json.dumps(stats_visitante, ensure_ascii=False)

            # Si el modelo tiene columna liga_id, también setearla
            if hasattr(p, "liga_id") and getattr(p, "liga_id") is None:
                setattr(p, "liga_id", liga_id)

        db.commit()
        print(
            f"Backfill terminado. total={total} updated={updated} "
            f"skipped_no_stats={skipped_no_stats} skipped_other_liga={skipped_other_liga}"
        )
    finally:
        db.close()

if __name__ == "__main__":
    main()
