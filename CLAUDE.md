# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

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

# Install dependencies
.venv/bin/pip install -r requirements.txt
```

### Frontend
```bash
cd frontend
npm run dev          # Vite dev server (localhost:5173)
npm run build        # tsc + vite build
npm run test         # logic tests (tsc + node --test)
npm run test:e2e     # Playwright E2E
```

### ML Training & Scripts
```bash
# Train B2 models (FROZEN — rarely needed)
.venv/bin/python -m backend.ml.train_b2_models

# Train B3 models
.venv/bin/python -m backend.ml.train_b3_models

# Hyperparameter tuning (Optuna)
.venv/bin/python -m backend.ml.tune_b3_models --cv-folds 5

# Daily pipeline (orchestrates all steps via API)
.venv/bin/python scripts/daily_pipeline.py --snapshot-date YYYY-MM-DD --base-url http://localhost:8000

# Data ingestion (all scripts accept --league-id, default 78)
.venv/bin/python scripts/ingest_fixtures_results.py --season 2024 --league-id 39
.venv/bin/python scripts/ingest_prematch_odds.py --snapshot-date YYYY-MM-DD --league-id 78
.venv/bin/python scripts/ingest_fixture_statistics.py --season 2024 --league-id 78

# Hybrid training (base model + per-league fine-tune)
.venv/bin/python -m backend.ml.train_b3_models --hybrid --leagues 78,39,140,135,88

# SHAP feature importance report
.venv/bin/python scripts/shap_report_b3.py
```

## Architecture

### Two-Layer Backend
- **FastAPI app** (`backend/main.py`) with SQLAlchemy ORM for CRUD tables (usuarios, partidos, apuestas, analisis_ia)
- **Raw sqlite3** for papertrade tables (paper_bets, prematch_value_signals, odds_snapshots, fixtures_results, pipeline_runs) — used for savepoint control and batch-insert performance
- Both access the same SQLite file (`database/fijini.db`, configurable via `DATABASE_URL`)

### Data Source Modes
Controlled by `DATA_SOURCE_MODE` env var (default: `api_football`):
- **`api_football`** — paid API-Football (v3.football.api-sports.io). Requires `API_FOOTBALL_KEY`.
- **`free_tier`** — free alternatives: football-data.org for fixtures/results, The Odds API for odds. Requires `ODDS_API_KEY` and `FOOTBALL_DATA_ORG_KEY`.

All data ingestion is routed through `backend/services/unified_data_source.py`, which proxies calls to the appropriate provider based on the mode. Free tier provider lives in `backend/services/free_tier_provider/` (football_data_org_client, xbet_scraper, team_mapper).

### Papertrade Pipeline
The core value-betting pipeline runs in order:
1. **sync-odds** — fetch odds for target (1xBet=11) and reference (Pinnacle=4) bookmakers
2. **compute-signals** — `scripts/compute_prematch_value_signals.py` builds ML feature vectors and computes edge signals
3. **pick** — select value bets exceeding edge threshold, apply Kelly criterion
4. **sync-results** — fetch match results
5. **ingest-stats** — ingest fixture statistics (shots, xG, possession, corners)
6. **settle** — settle paper bets against actual results
7. **check-calibration** — ECE + Brier drift detection; auto-fits online recalibrators when drift detected

Orchestrated by `scripts/daily_pipeline.py` (API-driven) or `backend/services/pipeline_runs_service.py` (scheduled via APScheduler).
Markets: 1 (Match Winner), 5 (O/U 2.5), 8 (BTTS), 45 (Corners — excluded from picks).
Scope constants live in `backend/papertrade_scope.py`.

### Multi-League Support
Configured via `PIPELINE_LEAGUE_IDS` env var (comma-separated, default: `78`).
Supported leagues: Bundesliga (78), Premier League (39), La Liga (140), Serie A (135), Eredivisie (88).
Registry: `backend/league_registry.py` — maps league IDs to name, country, sport_key, fbref_key.
All ingestion scripts accept `--league-id` CLI arg. Pipeline loops over configured leagues for ingest, compute, and calibration steps.

### ML Models
- **B2** (`backend/ml/b2/`) — XGBoost, 28 features, CalibratedClassifierCV, multi-league aware (league_id feature).
- **B3** (`backend/ml/b3/`) — Enhanced model, 119 features (dual windows 5/10, venue form, streaks, exp-decay, match stats, H2H, league one-hot, league-normalized goals). Schema `b3_v3`. Supports XGBoost + LightGBM ensemble via `backend/ml/b3/ensemble.py`. Per-market feature selection via `feature_subset` param.
- **Hybrid training** — `--hybrid` flag: base model on all leagues + fine-tune per league. CLI: `python -m backend.ml.train_b3_models --hybrid --leagues 78,39,140,135,88`.
- **Feature selection** (`backend/ml/b3/feature_selection.py`) — SHAP-based feature importance and selection.
- **Model registry** (`backend/services/papertrade_b2_model_registry.py`) — tries league-specific → b3_v3 → b3_v1 → b2_v1 in priority order. `get_market_bundle(market_id, league_id=None)`.
- **Calibration** — Platt scaling (sigmoid) or isotonic, both supported. Optuna tunes calibration method. Online recalibration: `backend/ml/b3/recalibration.py`.
- **Value report** (`backend/services/value_report_service.py`) — schema-aware dispatch (b2/b3 feature vectors).
- Trained artifacts stored in `ml_model/` directory.

### Frontend
React 18 + TypeScript + Vite + Tailwind CSS. Located in `frontend/`.
- API clients in `frontend/src/api/` (auth, partidos, apuestas, market, papertrade, pipeline, system)
- Feature modules in `frontend/src/features/` (auth, dashboard, partidos, apuestas, analisis, market, papertrade, settings, debug, system)
- Auth context in `frontend/src/context/`, routing in `frontend/src/router/`

### Routers
All FastAPI routers in `backend/routers/`: usuarios, partidos, partidos_admin, apuestas, analisis, market, papertrade, pipeline_control, system.
Auth via JWT (`backend/deps/auth.py`): `get_current_user` (all authenticated), `require_admin` (admin-only).

### Database
SQLAlchemy models in `backend/models.py`: Partido, Usuario, Apuesta, AnalisisIA.
Papertrade tables (paper_bets, prematch_value_signals, fixtures_results, odds_snapshots) are created by pipeline scripts, not by `init_db()`.

## Key Conventions

- Python 3.12, venv at `.venv/`
- scikit-learn>=1.8.0 uses `FrozenEstimator` (not `cv="prefit"`)
- xgboost>=3.2.0 required for sklearn 1.8 compatibility
- Calibration: `CalibratedClassifierCV(FrozenEstimator(model), method="sigmoid", cv=2)`
- Tests use `isolated_database` fixture for DB isolation; `conftest.py` guards against accessing the real `database/fijini.db`
- B2-only tests need `monkeypatch.setenv("PAPERTRADE_B3_ARTIFACT_DIR", str(tmp_path / "no_b3"))` to isolate from real B3 artifacts
- Test bookmaker rejection uses bookmaker_id=99 (not 4, since Pinnacle is allowed)
- `load_ft_fixture_rows` filters by `UPPER(status) = 'FT'` — tests must use status="FT"
- Registry error propagation: validation errors take priority over "NOT_FOUND"
- Hyperparam search `_evaluate_single_fold` catches ValueError for tiny calibration sets (falls back to uncalibrated)

## Environment Variables

| Variable | Purpose | Default |
|---|---|---|
| `SECRET_KEY` | JWT signing (required, rejects weak values) | — |
| `DATABASE_URL` | SQLite connection string | `sqlite:///database/fijini.db` |
| `API_FOOTBALL_KEY` | API-Football API key | — |
| `DATA_SOURCE_MODE` | `api_football` or `free_tier` | `api_football` |
| `ODDS_API_KEY` | The Odds API key (free tier odds) | — |
| `FOOTBALL_DATA_ORG_KEY` | football-data.org API key (free tier fixtures/results) | — |
| `SCHEDULER_ENABLED` | Enable APScheduler pipeline | `false` |
| `ALLOWED_ORIGINS` | CORS origins (JSON array or comma-separated) | `["http://localhost:5173"]` |
| `PIPELINE_LEAGUE_IDS` | Comma-separated league IDs for pipeline | `78` |
| `LEAGUE_ID` | Default league ID for scripts | `78` |
| `SEASON` | Default season for scripts | `2025` |
| `PAPERTRADE_B2_ARTIFACT_DIR` | B2 model artifacts path | `ml_model/artifacts/b2` |
| `PAPERTRADE_B3_ARTIFACT_DIR` | B3 model artifacts path | `ml_model/artifacts/b3` |
