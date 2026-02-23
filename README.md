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
│   │   ├── pipeline_control.py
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

### Pipeline operativo (admin)

- `POST /pipeline/runs`
- `GET /pipeline/runs`
- `GET /pipeline/runs/{run_id}`
- `GET /pipeline/observability`
- `GET /pipeline/scheduler`
- `POST /pipeline/scheduler/start`
- `POST /pipeline/scheduler/stop`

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

Suite unitaria (sin runtime HTTP/ASGI):

```bash
.venv/bin/pytest -q -m "not http_integration"
```

Suite de integración HTTP (endpoints FastAPI):

```bash
.venv/bin/pytest -q -m http_integration
```

Subsets útiles:

```bash
# Config/runtime
.venv/bin/pytest -q tests/test_config_validates_secret_key.py tests/test_runtime_config.py

# Seguridad market + sanitización de errores
.venv/bin/pytest -q tests/test_market_security_unit.py tests/test_error_sanitization_unit.py

# Hardening partidos + control de pipeline
.venv/bin/pytest -q tests/test_partidos_operational_hardening_integration.py tests/test_pipeline_control_endpoints.py
```

Tests automáticos de lógica frontend (filtros/estado/fecha de partidos):

```bash
npm --prefix frontend run test:logic
```

E2E frontend del panel de corrida diaria (Playwright):

```bash
npm --prefix frontend run test:e2e
```

`test:e2e` ejecuta `scripts/run_frontend_playwright_e2e.sh`, que:
- usa Playwright en Firefox,
- prepara `libasound` local para entornos sin `sudo`,
- y corre los escenarios reales del panel (`pending/running/success/failed`).

Si el entorno bloquea red externa, usar temporalmente la cobertura funcional de `test:logic` (`frontend/tests/pipeline_control_panel_e2e_like.test.ts`).

## Variables de entorno clave

Ejemplo base (`.env.example`):

- `SECRET_KEY`
- `DATABASE_URL` / `DATABASE_PATH`
- `ALLOWED_ORIGINS`
- `API_FOOTBALL_KEY`
- `ALLOW_SIMULATED_RECOMMENDATIONS` (default recomendado: `false`)
- `ML_ENABLED`
- `SCHEDULER_ENABLED`
- `PIPELINE_SCHEDULER_ENABLED`
- `PIPELINE_SCHEDULER_TIME_UTC`
- `PIPELINE_ALERTS_ENABLED`
- `PIPELINE_ALERT_STALE_AFTER_MINUTES`
- `PIPELINE_ALERT_FAILED_RUNS_STREAK`
- `PIPELINE_ALERT_MIN_MATCHES_FOR_OPERATING_DAY`
- `PIPELINE_ALERT_DEDUP_WINDOW_MINUTES`
- `PIPELINE_ALERT_WEBHOOK_URL`
- `PIPELINE_ALERT_SLACK_WEBHOOK_URL`
- `PIPELINE_ALERT_SMTP_HOST` / `PIPELINE_ALERT_SMTP_PORT` / `PIPELINE_ALERT_SMTP_FROM` / `PIPELINE_ALERT_SMTP_TO`
- `ADMIN_EMAILS`

## Notas

- La documentación API viva está en OpenAPI (`/docs`).
- Para detalle de inventario OpenAPI: `docs/openapi_inventory.txt`.
- Nota de performance frontend (bundle): `docs/frontend-bundle-note.md`.
- Runbook operativo de corrida diaria: `docs/pipeline_daily_runbook.md`.
