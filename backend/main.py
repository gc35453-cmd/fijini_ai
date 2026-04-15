# backend/main.py
from contextlib import asynccontextmanager
import logging
import os
import sqlite3

from dotenv import load_dotenv

load_dotenv()

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend import database
from backend.config import is_scheduler_enabled, parse_allowed_origins, validate_runtime_config
from backend.routers import (
    agents,
    analisis,
    apuestas,
    market,
    papertrade,
    partidos,
    partidos_admin,
    pipeline_control,
    system,
    usuarios,
)
from backend.services.sqlite_path import normalize_sqlite_path
from backend.services import pipeline_runs_service
from backend.utils import is_missing_fixtures_results_error
from scripts.papertrade_value_signals import ensure_fixtures_results_integrity


try:
    from backend.services.scheduler_service import start_scheduler
except ImportError:
    start_scheduler = None

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[logging.StreamHandler()],
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # --- startup ---
    validate_runtime_config()
    database.init_db()

    papertrade_db_path_raw = papertrade._get_database_path()
    papertrade_db_path = normalize_sqlite_path(papertrade_db_path_raw)
    core_db_path = normalize_sqlite_path(database.DATABASE_PATH)
    if papertrade_db_path != core_db_path:
        logger.warning(
            "Papertrade DB path differs from core DB path: papertrade_db_path=%s core_db_path=%s",
            papertrade_db_path,
            core_db_path,
        )

    try:
        if papertrade_db_path != ":memory:" and not os.path.exists(papertrade_db_path):
            logger.warning(
                "Skipping fixtures_results integrity install because DB file does not exist: path=%s raw_path=%s",
                papertrade_db_path,
                papertrade_db_path_raw,
            )
        else:
            with sqlite3.connect(papertrade_db_path) as conn:
                ensure_fixtures_results_integrity(conn)
                conn.commit()
    except sqlite3.OperationalError as exc:
        if is_missing_fixtures_results_error(exc):
            logger.warning(
                "Skipping fixtures_results integrity install because fixtures_results table is missing: path=%s error=%s",
                papertrade_db_path,
                exc,
            )
        else:
            raise

    if start_scheduler and is_scheduler_enabled():
        start_scheduler()
    pipeline_runs_service.start_pipeline_scheduler()

    try:
        yield
    finally:
        pipeline_runs_service.stop_pipeline_scheduler()


app = FastAPI(
    title="Avenor.ai API",
    description="Backend principal de Avenor.ai - motor de predicción y gestión de apuestas",
    version="2.0.0",
    lifespan=lifespan,
)


allowed_origins = parse_allowed_origins(os.getenv("ALLOWED_ORIGINS"))

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)

# Registrar routers principales
app.include_router(agents.router)
app.include_router(usuarios.router)
app.include_router(partidos.router)
app.include_router(apuestas.router)
app.include_router(partidos_admin.router)
app.include_router(analisis.router)
app.include_router(market.router)
app.include_router(papertrade.router)
app.include_router(pipeline_control.router)

# Registrar routers secundarios
app.include_router(system.router)


@app.get("/")
def root():
    return {
        "status": "ok",
        "message": "Bienvenido a Avenor.ai API 🚀",
        "version": "2.0.0",
    }



if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "backend.main:app",
        host=os.getenv("HOST", "0.0.0.0"),
        port=int(os.getenv("PORT", 8000)),
        reload=True,
    )
