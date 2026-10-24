# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Tone & Style
- Be terse and direct. No praise, no filler, no preamble, no trailing summaries.
- Lead with the answer or action. Skip "Great!", "Sure!", "Let me help you with that".
- Don't summarize what you just did — the user can read the diff.
- Only explain when non-obvious. Focus purely on engineering.
- Respond in Spanish unless the user switches to English.

## Commands

### Backend
```bash
# Run all tests (from project root)
.venv/bin/python -m pytest tests/ -x -q --tb=short

# Run a single test file
.venv/bin/python -m pytest tests/test_value_report_service_unit.py -x -q --tb=short

# Run a single test by name
.venv/bin/python -m pytest tests/test_value_report_service_unit.py -k "test_name" -x -q --tb=short

# Start dev server
.venv/bin/python -m uvicorn backend.main:app --reload

# Install dependencies (production)
.venv/bin/pip install -r requirements.txt

# Install dependencies (development — includes pytest, black, isort, etc.)
.venv/bin/pip install -r requirements-dev.txt

# Install Merv local LLM provider (optional — only if using CONTEXT_PROVIDER=local)
.venv/bin/pip install -r requirements-merv.txt
```

### Frontend
```bash
cd frontend
npm run dev          # Vite dev server (localhost:5173)
npm run build        # tsc + vite build
npm run test         # logic tests (tsc + node --test)
npm run test:e2e     # Playwright E2E
```

### Docker
```bash
# Production (Caddy + API + Redis — single command)
cp .env.example .env && nano .env   # Set SECRET_KEY, API_FOOTBALL_KEY
docker compose up -d                # Serves on ports 80/443 via Caddy

# Development (hot-reload + Vite dev server)
docker compose -f docker-compose.yml -f docker-compose.dev.yml up

# Mac Mini with external SSD (logs only; DB stays at ./database)
DATA_DIR=/Volumes/SSD/avenor docker compose up -d

# Run pipeline inside container
docker compose exec avenor-api python scripts/daily_pipeline.py --snapshot-date 2026-03-20

# Rebuild after code changes
docker compose build && docker compose up -d
```

### ML Training & Scripts
```bash
# Train B3 models (recommended: SHAP pruning)
.venv/bin/python -m backend.ml.train_b3_models --use-shap-features

# Hyperparameter tuning (Optuna)
.venv/bin/python -m backend.ml.tune_b3_models --cv-folds 5

# Daily pipeline (orchestrates all steps via API)
.venv/bin/python scripts/daily_pipeline.py --snapshot-date YYYY-MM-DD --base-url http://localhost:8000

# Data ingestion (all scripts accept --league-id, default 78)
.venv/bin/python scripts/ingest_fixtures_results.py --season 2024 --league-id 39
.venv/bin/python scripts/ingest_fixture_statistics.py --season 2024 --league-id 78

# Historical Pinnacle odds (from football-data.co.uk)
.venv/bin/python scripts/ingest_historical_odds_fdc.py --all

# Historical backtest
.venv/bin/python scripts/backtest_historical.py
.venv/bin/python scripts/backtest_historical.py --min-season 2023 --max-season 2024

# OOS backtest (train on 2020-2022, test on 2023-2024)
.venv/bin/python -m backend.ml.train_b3_models --artifact-dir ml_model/artifacts/b3_oos_v8 --max-season 2022 --use-shap-features
PAPERTRADE_B3_ARTIFACT_DIR=ml_model/artifacts/b3_oos_v8 .venv/bin/python scripts/backtest_historical.py --min-season 2023

# SHAP feature importance report
.venv/bin/python scripts/shap_report_b3.py
```

## Documentation
- **System walkthrough**: `docs/walkthrough.md` — complete technical guide (ML, pipeline, agents, Kelly, CLV)
- **Architecture**: `docs/architecture.md` — backend layers, pipeline steps, ML models, agents, Docker, frontend
- **Conventions**: `docs/conventions.md` — coding rules, test gotchas, schema versioning, backtest patterns
- **Data coverage**: `docs/data_backfill.md` — backfill status, odds gaps, OOS results, pick filters
- **Merv architecture**: `docs/merv_architecture.md` — local LLM context provider

## Architecture Summary
- **Two-layer backend**: FastAPI + SQLAlchemy (CRUD) / raw sqlite3 (papertrade). Same SQLite file.
- **14-step pipeline**: ingest → odds sync/prefetch → Betfair capture → compute_signals → pick → sync_results → stats → settle → CLV → calibration → cleanup. See `docs/architecture.md`.
- **ML**: B3 v9, 143 features, XGBoost, SHAP-pruned. Per-line M5 models. ELO ratings retained from v8 (#1 SHAP family for M1).
- **Agents**: 4 parallel agents → EscalationGate → ContextAgent (Gemini) → ConsensusEngine.
- **Bankroll**: EUR compounding, adaptive Kelly tiers, drawdown pause, execution confirmation.
- **11 leagues**: Bundesliga (78), PL (39), La Liga (140), Serie A (135), Eredivisie (88), Ligue 1 (61), Brasileirão (71), Süper Lig (203), Primeira Liga (94), Jupiler Pro League (144), Premiership (179).
- **Frontend**: React 18 + Vite + Tailwind + TanStack Query + Zustand. Pages: Dashboard, Picks, Performance.
- **Docker**: Caddy + API + Redis. Same-origin. Multi-arch.

## Environment Variables

| Variable | Purpose | Default |
|---|---|---|
| `SECRET_KEY` | JWT signing (required, rejects weak values) | — |
| `DATABASE_URL` | SQLite connection string | `sqlite:///database/avenor.db` |
| `API_FOOTBALL_KEY` | API-Football API key | — |
| `DATA_SOURCE_MODE` | `api_football` or `free_tier` | `api_football` |
| `ODDS_API_KEY` | The Odds API key (free tier odds) | — |
| `FOOTBALL_DATA_ORG_KEY` | football-data.org API key (free tier fixtures/results) | — |
| `SCHEDULER_ENABLED` | Enable legacy ML scheduler | `false` |
| `PIPELINE_SCHEDULER_ENABLED` | Enable papertrade pipeline scheduler | `false` |
| `PIPELINE_SCHEDULER_TIMES_UTC` | Comma-separated HH:MM schedule (first=full, rest=settle-only) | `03:15` |
| `ALLOWED_ORIGINS` | CORS origins (JSON array or comma-separated) | `["http://localhost:5173"]` |
| `PIPELINE_LEAGUE_IDS` | Comma-separated league IDs for pipeline | `78` |
| `LEAGUE_ID` | Default league ID for scripts | `78` |
| `SEASON` | Default season for scripts | `2025` |
| `PAPERTRADE_B3_ARTIFACT_DIR` | B3 model artifacts path | `ml_model/artifacts/b3` |
| `REDIS_URL` | Redis connection for agent cache | — (optional) |
| `GEMINI_API_KEY` | Google Gemini API key for ContextAgent | — (optional) |
| `CONTEXT_PROVIDER` | Context provider: `gemini` or `local` (Merv) | `gemini` |
| `MERV_MODEL_PATH` | Absolute path to GGUF model file | — |
| `SITE_ADDRESS` | Caddy TLS: domain / `localhost` / `:80` | `localhost` |
| `DATA_DIR` | Host path for **logs** bind mount (DB always uses `./database`) | `./data` |
| `HTTP_PORT` | Host port for Caddy HTTP | `80` |
| `HTTPS_PORT` | Host port for Caddy HTTPS | `443` |
| `BETFAIR_APP_KEY` | Betfair Exchange application key | — (optional) |
| `BETFAIR_USERNAME` | Betfair account username | — |
| `BETFAIR_PASSWORD` | Betfair account password | — |
| `BETFAIR_CERT_PATH` | Path to Betfair SSL .crt file | — |
| `BETFAIR_KEY_PATH` | Path to Betfair SSL .key file | — |

## Custom Claude Code Tools

### Skills (`.claude/skills/`)
- `/run-pipeline <date> [league]` — execute full papertrade pipeline for a snapshot date
- `/test-market <market_id>` — run tests filtered by market ID or keyword
- `/backfill <league_id> <seasons>` — orchestrate historical data backfill
- `/check-calibration [league_id]` — verify model calibration drift per league

### Subagents (`.claude/agents/`)
- **code-reviewer** — read-only security and conventions review (cannot edit files)
- **test-runner** — run tests, diagnose failures, report actionable fixes (read-only)
- **db-inspector** — explore SQLite schema and data in read-only mode

### Hooks (`.claude/hooks/`)
- **PostToolUse** (Edit/Write) — auto-format Python files with `isort` + `black`
- **PreToolUse** (Edit/Write) — block edits to `.env`, `database/avenor.db`, `ml_model/artifacts/`
- **Notification** — desktop alert (PowerShell toast on WSL2, `notify-send` on Linux)

### MCP Servers (`.mcp.json`)
- **CocoIndex** — semantic code search (use English technical queries for best results)
- **SQLite** — natural language queries against `database/avenor.db`
- **GitHub** — use `gh` CLI directly (MCP server disabled due to WSL2 OAuth incompatibility)
