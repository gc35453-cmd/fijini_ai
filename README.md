# Fijini.ai (v2.0.0)

[![Version](https://img.shields.io/badge/version-2.0.0-blue.svg)](#)
[![Python](https://img.shields.io/badge/python-3.12-green.svg)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.104+-teal.svg)](https://fastapi.tiangolo.com/)

Backend + frontend para análisis deportivo, señales de valor (prematch), papertrade y administración operativa.

## Contenido

- Arquitectura
- Requisitos
- Setup local
- Docker
- Endpoints principales
- Testing
- Variables de entorno

## Arquitectura

```text
Fijini_ai_web/
├── backend/
│   ├── main.py
│   ├── database.py
│   ├── models.py
│   ├── schemas.py
│   ├── deps/
│   ├── routers/
│   │   ├── usuarios.py
│   │   ├── partidos.py
│   │   ├── partidos_admin.py
│   │   ├── apuestas.py
│   │   ├── analisis.py
│   │   ├── market.py
│   │   ├── papertrade.py
│   │   ├── ml_admin.py
│   │   └── system.py
│   └── services/
├── frontend/
│   ├── src/
│   │   ├── router/
│   │   ├── features/
│   │   ├── api/
│   │   └── layout/
│   └── vite.config.ts
├── scripts/
├── tests/
├── database/
├── Dockerfile
├── docker-compose.yml
└── README.md
```

## Requisitos

- Python 3.12+
- Node.js 18+
- npm

## Setup local

### 1) Backend

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Variables mínimas obligatorias para levantar backend:

- `SECRET_KEY` (obligatoria)
- `DATABASE_URL` o `DATABASE_PATH` (si no se define, usa SQLite local)

Levantar API:

```bash
.venv/bin/uvicorn backend.main:app --reload --host 0.0.0.0 --port 8000
```

### 2) Frontend

```bash
cd frontend
npm install
npm run dev
```

Frontend por defecto en `http://localhost:5173`.

### 3) Docs OpenAPI

- Swagger: `http://localhost:8000/docs`
- Redoc: `http://localhost:8000/redoc`

## Docker

El repositorio incluye `Dockerfile` para backend y `docker-compose.yml`.

```bash
docker compose up --build
```

API disponible en `http://localhost:8000`.

## Endpoints principales

### Core

- `GET /`
- `GET /health`
- `GET /system/health`
- `GET /system/info`
- `GET /system/db/tables` (admin)

### Usuarios

- `POST /usuarios/registro`
- `POST /usuarios/login`
- `GET /usuarios/me`

### Partidos / análisis

- `POST /partidos/analizar`
- `GET /analisis/exportar`
- `GET /analisis/historial`
- `GET /analisis/stats/resumen`
- `GET /analisis/{analisis_id}`
- `DELETE /analisis/{analisis_id}` (admin)
- `DELETE /analisis/bulk` (admin)

### Apuestas

- `POST /apuestas`
- `GET /apuestas/recomendar`
- `GET /apuestas/historial`
- `GET /apuestas/{apuesta_id}`
- `PATCH /apuestas/{apuesta_id}`

### Market / signals

- `GET /market/value-signals` (requiere auth)

### Papertrade

- `POST /papertrade/pick`
- `POST /papertrade/settle`
- `GET /papertrade/pending`
- `POST /papertrade/fixtures-results`
- `POST /papertrade/sync-results`
- `POST /papertrade/sync-odds`
- `GET /papertrade/value-report`
- `GET /papertrade/summary`
- `GET /papertrade/bets`
- `GET /papertrade/calibration-report`

### Admin ML

- `GET /ml/status`
- `POST /ml/predict`
- `POST /ml/generate-dataset`
- `POST /ml/train`
- `POST /ml/reload`
- `GET /ml/metrics`

## Testing

Suite completa:

```bash
.venv/bin/pytest -q
```

Subsets útiles:

```bash
# Config/runtime
.venv/bin/pytest -q tests/test_config_validates_secret_key.py tests/test_runtime_config.py

# Seguridad market + sanitización de errores
.venv/bin/pytest -q tests/test_market_security_unit.py tests/test_error_sanitization_unit.py
```

## Variables de entorno clave

Ejemplo base (`.env.example`):

- `SECRET_KEY`
- `DATABASE_URL` / `DATABASE_PATH`
- `ALLOWED_ORIGINS`
- `API_FOOTBALL_KEY`
- `ML_ENABLED`
- `SCHEDULER_ENABLED`
- `ADMIN_EMAILS`

## Notas

- La documentación API viva está en OpenAPI (`/docs`).
- Para detalle de inventario OpenAPI: `docs/openapi_inventory.txt`.
- Nota de performance frontend (bundle): `docs/frontend-bundle-note.md`.
