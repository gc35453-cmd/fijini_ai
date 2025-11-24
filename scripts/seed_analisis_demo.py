# scripts/seed_analisis_demo.py

from datetime import datetime, timedelta
import json

from backend.database import SessionLocal
from backend.models import Partido, AnalisisIA


def seed_analisis_demo():
    db = SessionLocal()
    try:
        # Evitar duplicar datos si ya corriste el script antes
        existing = db.query(AnalisisIA).count()
        if existing > 0:
            print(f"Ya hay {existing} análisis en la base. No se agregan datos demo.")
            return

        ahora = datetime.utcnow()

        # 1) Crear algunos partidos de prueba
        partido1 = Partido(
            match_id="RIV-BOC-001",
            equipo_local="River Plate",
            equipo_visitante="Boca Juniors",
            fecha=ahora + timedelta(days=1),
            liga="Liga Profesional Argentina",
            stats_local=json.dumps({"goles_promedio": 2.1, "posesion": 58}),
            stats_visitante=json.dumps({"goles_promedio": 1.3, "posesion": 42}),
        )

        partido2 = Partido(
            match_id="RMA-FCB-001",
            equipo_local="Real Madrid",
            equipo_visitante="Barcelona",
            fecha=ahora + timedelta(days=2),
            liga="La Liga",
            stats_local=json.dumps({"goles_promedio": 2.4, "posesion": 60}),
            stats_visitante=json.dumps({"goles_promedio": 1.9, "posesion": 55}),
        )

        db.add_all([partido1, partido2])
        db.commit()
        db.refresh(partido1)
        db.refresh(partido2)

        # 2) Crear análisis de prueba asociados a esos partidos
        analisis1 = AnalisisIA(
            partido_id=partido1.id,
            equipo_local=partido1.equipo_local,
            equipo_visitante=partido1.equipo_visitante,
            probabilidad_local=0.72,
            probabilidad_empate=0.18,
            probabilidad_visitante=0.10,
            confianza=0.80,
            kelly_stake=0.025,
            recomendacion="Local",
            stats_local=partido1.stats_local,
            stats_visitante=partido1.stats_visitante,
            kelly_json=json.dumps({"local": {"valor": 0.025, "cuota": 1.9}}),
            fecha_analisis=ahora,
        )

        analisis2 = AnalisisIA(
            partido_id=partido2.id,
            equipo_local=partido2.equipo_local,
            equipo_visitante=partido2.equipo_visitante,
            probabilidad_local=0.55,
            probabilidad_empate=0.22,
            probabilidad_visitante=0.23,
            confianza=0.70,
            kelly_stake=0.018,
            recomendacion="Ambos marcan",
            stats_local=partido2.stats_local,
            stats_visitante=partido2.stats_visitante,
            kelly_json=json.dumps({"ambos_marcan": {"valor": 0.018, "cuota": 1.8}}),
            fecha_analisis=ahora,
        )

        db.add_all([analisis1, analisis2])
        db.commit()

        registros = db.query(AnalisisIA).all()
        print("Análisis demo cargados:")
        for a in registros:
            print(
                f"ID={a.id} | {a.equipo_local} vs {a.equipo_visitante} "
                f"| confianza={a.confianza} | recomendacion={a.recomendacion}"
            )

    finally:
        db.close()


if __name__ == "__main__":
    seed_analisis_demo()
