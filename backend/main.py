# backend/main.py
#from backend.custom_docs import router as custom_docs_router 
from datetime import datetime
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
import json
import os
import logging

# Routers del proyecto
from backend.routers import (
    usuarios,
    partidos,
    apuestas,
    partidos_admin,
    analisis,
)

from backend import database
from sqlalchemy import text

# Routers
# /system debe estar siempre disponible (healthcheck operativo)
from backend.routers import system

# /ml_admin: comportamiento explícito por entorno
ML_ENABLED = os.getenv("ML_ENABLED", "false").lower() == "true"

ml_admin = None
if ML_ENABLED:
    try:
        from backend.routers import ml_admin  # type: ignore
    except ImportError as exc:
        raise RuntimeError(
            f"ML_ENABLED=true pero no se pudo importar backend.routers.ml_admin: {exc}"
        ) from exc

# Servicios opcionales (por ejemplo, reentrenamiento automático)
try:
    from backend.services.scheduler_service import start_scheduler
except ImportError:
    start_scheduler = None

# Configurar logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[logging.StreamHandler()],
)

logger = logging.getLogger(__name__)

# Crear la instancia de la app FastAPI
app = FastAPI(
    title="Fijini.ai API",
    description="Backend principal de Fijini.ai - motor de predicción y gestión de apuestas",
    version="2.0.0",
)

# Inicializar base de datos en el arranque del módulo
@app.on_event("startup")
def on_startup():
    database.init_db()

# CORS (lee ALLOWED_ORIGINS desde .env como JSON array)
allowed_origins_raw = os.getenv("ALLOWED_ORIGINS", '["http://localhost:5173"]')

try:
    allowed_origins = json.loads(allowed_origins_raw)
    if not isinstance(allowed_origins, list):
        raise ValueError("ALLOWED_ORIGINS debe ser un JSON array")
except Exception as exc:
    logger.warning("ALLOWED_ORIGINS inválido (%s). Usando default. Error: %s", allowed_origins_raw, exc)
    allowed_origins = ["http://localhost:5173"]

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Registrar routers principales
#app.include_router(custom_docs_router)
app.include_router(usuarios.router)
app.include_router(partidos.router)
app.include_router(apuestas.router)
app.include_router(partidos_admin.router)
app.include_router(analisis.router)

# Registrar routers secundarios
app.include_router(system.router)
if ML_ENABLED:
    app.include_router(ml_admin.router)

# Ruta base
@app.get("/")
def root():
    return {
        "status": "ok",
        "message": "Bienvenido a Fijini.ai API 🚀",
        "version": "2.0.0"
    }


@app.get("/health", tags=["System"])
def health_check():
    status = "ok"
    db_status = "ok"
    try:
        with database.SessionLocal() as session:
            session.execute(text("SELECT 1"))
    except Exception as exc:  # noqa: BLE001
        logging.getLogger(__name__).error("Health check DB error: %s", exc)
        status = "degraded"
        db_status = f"error: {exc}"

    return {
        "status": status,
        "database": db_status,
        "timestamp": datetime.utcnow().isoformat(),
    }

# Inicializar scheduler de ML si existe y está habilitado
if start_scheduler and os.getenv("ML_ENABLED", "false").lower() == "true":
    start_scheduler()

# Punto de entrada manual (para ejecutar con python main.py)
if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "backend.main:app",
        host=os.getenv("HOST", "0.0.0.0"),
        port=int(os.getenv("PORT", 8000)),
        reload=True
    )
