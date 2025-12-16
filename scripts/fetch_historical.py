import os, time, logging, json, random
from datetime import datetime, timedelta

# 👇 AGREGAR ESTO
import sys
from pathlib import Path

# Ruta raíz del proyecto (la carpeta que contiene 'backend' y 'scripts')
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.database import SessionLocal
from backend import models
from backend.services.api_football_service import (
    obtener_partidos_por_fecha,
    obtener_estadisticas_partido,
)

# Configuración
API_MODE = os.getenv("API_MODE", "simulado").lower()
logging.basicConfig(level=logging.INFO)
log = logging.getLogger("fetch_history")

# =========================
# 🔹 MODO SIMULADO
# =========================
def _generate_fake_stats():
    """Genera estadísticas aleatorias y realistas para un equipo."""
    return {
        "goals": random.randint(0, 4),
        "shots_on_goal": random.randint(2, 10),
        "ball_possession": random.randint(40, 60),
        "yellow_cards": random.randint(0, 3),
        "red_cards": random.randint(0, 1)
    }

def _simulate_matches(db: SessionLocal, cantidad: int = 50): #type: ignore
    """Crea partidos ficticios con estadísticas simuladas."""
    equipos_local = [
        "River Plate", "Boca Juniors", "Racing Club", "San Lorenzo",
        "Lanús", "Newell's", "Rosario Central", "Huracán",
        "Tigre", "Argentinos Juniors", "Estudiantes", "Independiente"
    ]

    for i in range(cantidad):
        local = random.choice(equipos_local)
        visitante = random.choice([t for t in equipos_local if t != local])

        fecha = datetime.now() - timedelta(days=random.randint(1, 100))
        liga = "Liga Profesional (Simulada)"

        stats_local = _generate_fake_stats()
        stats_visitante = _generate_fake_stats()

        partido = models.Partido(
            liga=liga,
            equipo_local=local,
            equipo_visitante=visitante,
            fecha=fecha,
            stats_local=json.dumps(stats_local),
            stats_visitante=json.dumps(stats_visitante)
        )
        db.add(partido)

    db.commit()
    log.info(f"✅ {cantidad} partidos simulados agregados a la base.")


# =========================
# 🔹 MODO REAL (API-FOOTBALL)
# =========================
def _map_stats(api_stats_resp):
    """Convierte la respuesta de API-Football a dicts locales y visitantes."""
    def stats_to_dict(entry):
        d = {}
        for s in entry.get("statistics", []):
            k = (s.get("type") or "").lower().replace(" ", "_")
            v = s.get("value") or 0
            if isinstance(v, str) and v.endswith("%"):
                try:
                    v = float(v.replace("%", ""))
                except:
                    v = 0
            d[k] = v
        return d

    if not api_stats_resp or len(api_stats_resp) != 2:
        return {}, {}

    home = stats_to_dict(api_stats_resp[0])
    away = stats_to_dict(api_stats_resp[1])
    return home, away


def _fetch_real_data(db: SessionLocal): #type: ignore
    """Descarga datos reales desde API-Football."""
    from requests.exceptions import HTTPError

    for d in range(1, 31):  # últimos 30 días
        day = (datetime.now() - timedelta(days=d)).strftime("%Y-%m-%d")
        try:
            fixtures = obtener_partidos_por_fecha(day)
        except HTTPError as e:
            log.error(f"⚠️ Error HTTP ({e.response.status_code}) en {day}. Saltando...")
            continue

        log.info(f"{day}: {len(fixtures)} partidos encontrados")
        for fx in fixtures:
            try:
                fixture = fx.get("fixture", {})
                league = fx.get("league", {})
                teams = fx.get("teams", {})

                fixture_id = fixture.get("id")
                liga = league.get("name")
                home = teams.get("home", {}).get("name")
                away = teams.get("away", {}).get("name")
                fecha_iso = fixture.get("date")

                # Evitar duplicados
                existe = db.query(models.Partido).filter(
                    models.Partido.equipo_local == home,
                    models.Partido.equipo_visitante == away,
                    models.Partido.fecha == fecha_iso
                ).first()

                if existe:
                    continue

                p = models.Partido(
                    liga=liga,
                    equipo_local=home,
                    equipo_visitante=away,
                    fecha=fecha_iso,
                    stats_local=None,
                    stats_visitante=None
                )
                db.add(p)
                db.commit()
                db.refresh(p)

                stats_api = obtener_estadisticas_partido(fixture_id)
                home_stats, away_stats = _map_stats(stats_api)

                p.stats_local = json.dumps(home_stats)
                p.stats_visitante = json.dumps(away_stats)
                db.commit()

                log.info(f"Guardado: {home} vs {away} ({liga})")
                time.sleep(0.35)
            except Exception as e:
                log.warning(f"⚠️ Fixture omitido: {e}")


# =========================
# 🔹 FUNCIÓN PRINCIPAL
# =========================
def main():
    db = SessionLocal()
    try:
        if API_MODE == "simulado":
            log.info("🧠 Ejecutando en modo SIMULADO.")
            _simulate_matches(db, cantidad=50)
        elif API_MODE == "real":
            log.info("🌍 Ejecutando en modo REAL (API-Football).")
            _fetch_real_data(db)
        else:
            log.error(f"⚠️ Modo desconocido: {API_MODE}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
