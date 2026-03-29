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

# Mac Mini with external SSD
DATA_DIR=/Volumes/SSD/avenor docker compose up -d

# Run pipeline inside container
docker compose exec avenor-api python scripts/daily_pipeline.py --snapshot-date 2026-03-20

# Rebuild after code changes
docker compose build && docker compose up -d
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
.venv/bin/python scripts/ingest_fixture_statistics.py --season 2024 --league-id 78

# Historical odds backfill (from API-Football — upcoming fixtures only)
.venv/bin/python scripts/fetch_historical_odds.py --league-id 78 --season 2024 --dry-run
.venv/bin/python scripts/fetch_historical_odds.py --all-leagues --season 2025

# Historical Pinnacle odds (from football-data.co.uk — played fixtures)
.venv/bin/python scripts/ingest_historical_odds_fdc.py --all --dry-run
.venv/bin/python scripts/ingest_historical_odds_fdc.py --all
.venv/bin/python scripts/ingest_historical_odds_fdc.py --league-id 39 --season 2024

# Historical backtest (M1 + M5 + M31 with Pinnacle odds)
.venv/bin/python scripts/backtest_historical.py
.venv/bin/python scripts/backtest_historical.py --min-season 2023 --max-season 2024
.venv/bin/python scripts/backtest_historical.py --simulate-xbet  # simulate 1xBet execution odds

# OOS backtest (train on 2020-2022, test on 2023-2024)
.venv/bin/python -m backend.ml.train_b3_models --artifact-dir ml_model/artifacts/b3_oos_v8 --max-season 2022 --use-shap-features
PAPERTRADE_B3_ARTIFACT_DIR=ml_model/artifacts/b3_oos_v8 .venv/bin/python scripts/backtest_historical.py --min-season 2023

# Agent consensus optimization (Optuna)
.venv/bin/python scripts/optimize_consensus.py --n-trials 50

# Backfill agent predictions for settled fixtures
.venv/bin/python scripts/backfill_predictions.py --league-id 78 --limit 50

# Hybrid training (base model + per-league fine-tune)
.venv/bin/python -m backend.ml.train_b3_models --hybrid --leagues 78,39,140,135,88

# Retrain with Optuna-tuned per-market hyperparams
.venv/bin/python -m backend.ml.train_b3_models --hybrid --leagues 78,39,140,135,88 --use-tuned-params

# Retrain with SHAP pruning (recommended default)
.venv/bin/python -m backend.ml.train_b3_models --use-shap-features

# Train on subset of seasons (for OOS evaluation)
.venv/bin/python -m backend.ml.train_b3_models --max-season 2022 --artifact-dir ml_model/artifacts/b3_oos_v8

# SHAP feature importance report (generates ml_model/shap_reports/)
.venv/bin/python scripts/shap_report_b3.py
```

## Architecture

### Two-Layer Backend
- **FastAPI app** (`backend/main.py`) with SQLAlchemy ORM for CRUD tables (usuarios, partidos, apuestas, analisis_ia)
- **Raw sqlite3** for papertrade tables (paper_bets, prematch_value_signals, odds_snapshots, fixtures_results, pipeline_runs) — used for savepoint control and batch-insert performance
- Both access the same SQLite file (`database/avenor.db`, configurable via `DATABASE_URL`)

### Odds Data Lake
Single source of truth: `odds_snapshots` table (`backend/services/odds_snapshots_service.py`).
- **UNIQUE constraint**: `(fixture_id, market_id, line, selection_key, provider_selection, bookmaker_id, source)` — no `captured_at_utc`, so each market coordinate has exactly one row per source.
- **`odds_hash`** column (SHA-256[:16] of `f"{odds:.4f}"`) detects actual line movement vs timestamp-only refresh. `persist_odds_snapshots()` has 3-branch logic: insert (new key), update (hash differs = line movement), refresh (hash matches = only update timestamp).
- `compute_odds_hash(odds)` in `odds_snapshots_service.py`.
- Schema migration runs inline in `ensure_odds_snapshots_schema()` — detects old schema, deduplicates via `ROW_NUMBER`, and backfills `odds_hash`.

### API Response Cache
Redis-based (`backend/services/api_cache_redis.py`). Keys: `apicache:` prefix + SHA-256 of `provider|path|params`. Native TTL via `setex()` — no manual purge. Graceful degradation: all functions become no-ops if Redis unavailable. Test injection: `set_redis_client(fakeredis.FakeRedis())` / `reset_redis_client()`.

### Devigging
`backend/devig.py` — two methods for removing bookmaker margin from odds:
- **Power Method** (Logarithmic/Shin-like): Newton-Raphson solver for `sum(p_i^(1/k)) = 1`. Corrects favourite-longshot bias (FLB). Used by default in `MarketAgent` and `value_report_service`. Guard: falls back to proportional devig if `k <= 0` during iteration.
- **Proportional Method**: simple `(1/odds) / overround` — FLB-blind fallback.

### Data Source Modes
Controlled by `DATA_SOURCE_MODE` env var (default: `api_football`):
- **`api_football`** — paid API-Football (v3.football.api-sports.io). Subscription active. Requires `API_FOOTBALL_KEY`.
- **`free_tier`** — free alternatives: football-data.org for fixtures/results, The Odds API for odds. Requires `ODDS_API_KEY` and `FOOTBALL_DATA_ORG_KEY`.

All data ingestion is routed through `backend/services/unified_data_source.py`, which proxies calls to the appropriate provider based on the mode. Free tier provider lives in `backend/services/free_tier_provider/` (football_data_org_client, xbet_scraper, team_mapper).

### Papertrade Pipeline
The core value-betting pipeline runs 13 steps in order:
1. **ingest** — ingest fixtures and results for configured leagues
2. **sync_partidos** — sync fixtures to SQLAlchemy `partidos` table
3. **sync_odds** — fetch odds for target (1xBet=11) and reference (Pinnacle=4) bookmakers
4. **prefetch_upcoming_odds** — capture pre-match odds for fixtures in the next 7 days (builds historical odds data going-forward for CLV analysis and model training)
5. **compute_signals** — `scripts/compute_prematch_value_signals.py` builds ML feature vectors and computes edge signals. Snapshot date validated with 72h tolerance window (`MAX_SNAPSHOT_AGE_DAYS=3`); rejects future dates and dates >3 days old.
6. **pick** — select value bets exceeding edge threshold across all active markets (1, 5, 8, 10, 31), apply Kelly criterion. Deduplication is per `(fixture_id, market_id)` — independent markets on the same fixture can coexist.
7. **sync_results_dry** — fetch match results (dry run validation)
8. **sync_results_commit** — commit match results
9. **ingest_stats** — ingest fixture statistics (shots, xG, possession, corners)
10. **settle** — settle paper bets against actual results
11. **capture_clv** — backfill closing odds for bets missing them (`capture_closing_odds()` in `scripts/papertrade_value_signals.py`)
12. **check_calibration** — ECE + Brier drift detection; auto-fits online recalibrators when drift detected
13. **cleanup** — post-pipeline cleanup

Orchestrated by `scripts/daily_pipeline.py` (API-driven) or `backend/services/pipeline_runs_service.py` (scheduled via APScheduler).
Markets supported: 1 (Match Winner), 5 (Goals O/U 1.5/2.5/3.5), 8 (BTTS), 10 (Double Chance), 31 (Asian Handicap), 45 (Corners O/U), 80 (Cards O/U).
Active for picks: 1, 5, 8, 10, 31, 45, 80 (all markets).
Market 10 and 31 derive probabilities from Market 1 model (no dedicated model). Market 5 has per-line ML models for 1.5, 2.5, and 3.5 lines — `get_market_bundle(5, line=1.5)` loads line-specific model, falls back to 2.5 anchor model.
Markets 45 (Corners) and 80 (Cards) use dedicated ML models trained on anchor lines (9.5 corners, 4.5 yellow cards). Non-anchor lines fall back to Pinnacle baseline devig. Market 80 requires 5% min edge (vs 3% global) due to sparse odds data.
CLV (Closing Line Value): `ln(closing_odds / pick_odds)` — positive = beat the closing line. `capture_closing_odds()` backfills closing odds during settle. `GET /papertrade/performance` returns CLV metrics overall, per-market, and per-league (`by_league` breakdown).
CLV capture is **line-aware**: `_line_for_paper_bet()` extracts the numeric line from the selection string (e.g., "Over 2.5" → 2.5) and the closing odds query filters by `(fixture_id, market_id, selection_key, line, bookmaker_id)`. Without the `line` filter, markets with multiple lines (M5, M31, M45, M80) would match the wrong closing odds.
Scope constants live in `backend/papertrade_scope.py`.

### Multi-League Support
Configured via `PIPELINE_LEAGUE_IDS` env var (comma-separated, default: `78`).
Supported leagues: Bundesliga (78), Premier League (39), La Liga (140), Serie A (135), Eredivisie (88), Ligue 1 (61), Brasileirão (71), Süper Lig (203), Primeira Liga (94).
Registry: `backend/league_registry.py` — maps league IDs to name, country, sport_key, fbref_key.
All ingestion scripts accept `--league-id` CLI arg. Pipeline loops over configured leagues for ingest, compute, and calibration steps.

### ML Models
- **B2** (`backend/ml/b2/`) — Legacy XGBoost, 28 features. Artifacts removed; code kept as fallback reference only.
- **B3** (`backend/ml/b3/`) — Enhanced model, 141 features (dual windows 5/10, venue form, streaks, exp-decay, match stats, corner/card-specific stats, H2H, league one-hot for 9 leagues, league-normalized goals, fixture congestion, referee profiles, ELO ratings). Schema `b3_v8`. Supports XGBoost + LightGBM ensemble via `backend/ml/b3/ensemble.py`. Per-market feature selection via `feature_subset` param.
- **ELO ratings** (b3_v8) — League-local ELO in `backend/ml/b3/elo.py`. Config: K=20, home_advantage=60, season_reversion=0.67, base_rating=1500. 4 features: `home_elo_rating`, `away_elo_rating`, `diff_elo_rating`, `home_elo_expected_score`. `compute_elo_state()` does single chronological pass saving pre-match snapshots. `resolve_runtime_elo_snapshot()` is side-effect free (never mutates state). `diff_elo_rating` is the #1 SHAP feature for M1.
- **Corner/card features** (b3_v4+) — `build_corner_card_features()` in `features.py` computes conceded averages and dominance ratios from opponent stats: `avg_corners_conceded`, `corner_dominance`, `avg_cards_conceded` per team + differentials. Opponent stats populated in `_to_team_view_match()` via `stats_lookup`.
- **Fixture congestion** (b3_v5) — `compute_matches_last_n_days()` counts matches in last 14 days per team. Captures fatigue/fixture pile-up effect.
- **Referee profiles** (b3_v5) — `_build_referee_profiles()` in `dataset.py` aggregates avg yellow cards and avg fouls per referee from historical `fixture_statistics` joined with `fixtures_results.referee_name`. Defaults to 0.0 for unknown referees.
- **Hybrid training** — `--hybrid` flag: base model on all leagues + fine-tune per league. CLI: `python -m backend.ml.train_b3_models --hybrid --leagues 78,39,140,135,88`.
- **SHAP feature pruning** — `--use-shap-features` flag loads per-market feature subsets from `ml_model/shap_reports/` (top 90% cumulative SHAP importance). Models trained with pruned features: M1=85, M5=71, M8=78, M45=94, M80=46. Registry validates features as subset of schema. After adding new features, must retrain WITHOUT `--use-shap-features` first, run `scripts/shap_report_b3.py` to generate new reports, then retrain WITH `--use-shap-features`.
- **Per-line M5 models** — `train_all_markets()` trains dedicated O/U models for lines 1.5 and 3.5 in addition to the 2.5 anchor. Artifacts: `market_5_line_15_bundle.joblib`, `market_5_line_35_bundle.joblib`. Label function: `_label_market_5_line(goals_home, goals_away, line)`.
- **Model registry** (`backend/services/papertrade_b2_model_registry.py`) — tries line-specific → league-specific → b3_v8 → b3_v7 → b3_v6 → b3_v5 → b3_v4 → b3_v3 → b3_v1 → b2_v1 in priority order. `get_market_bundle(market_id, league_id=None, line=None)`. Validates feature subset membership (not strict equality) for SHAP-pruned models.
- **Calibration** — Platt scaling (sigmoid) or isotonic, both supported. Optuna tunes calibration method. Online recalibration: `backend/ml/b3/recalibration.py`. Auto-triggered by `pipeline_runs_service.py` when drift detected — persists recalibrators with joblib; loaded by `_try_apply_recalibrator()` in `value_report_service.py`. `_try_apply_recalibrator` clamps calibrator output to `[1e-9, 1.0]` before normalization. `load_settled_predictions()` uses `model_prob` column (same domain as recalibrator input) with fallback to `1/fair_odds` for legacy rows.
- **Value report** (`backend/services/value_report_service.py`) — schema-aware dispatch (b2/b3 feature vectors). Schema check includes all B3 versions: `(B3_SCHEMA_VERSION, B3_V7_SCHEMA_VERSION, B3_V6_SCHEMA_VERSION, B3_V5_SCHEMA_VERSION, B3_V4_SCHEMA_VERSION, B3_V3_SCHEMA_VERSION, B3_V1_SCHEMA_VERSION)`.
- **CLV guard** — `_build_clv_reduction_map()` in `scripts/papertrade_value_signals.py` reduces Kelly fraction by 50% for markets with `avg_clv < -0.05` over 50+ settled bets.
- **H2H confidence scaling** — `build_h2h_features()` scales rate-based H2H features by `min(1, √n/√last_n)` so that 1 meeting gets ~45% weight vs 5 meetings at 100%. This prevents thin H2H data from having disproportionate influence.
- **Recalibrator cache** — `_RECALIBRATOR_CACHE` and `_RECALIBRATOR_MISSING` in `value_report_service.py` cache loaded recalibrators in-memory. `clear_recalibrator_cache()` must be called after saving new recalibrators (done automatically in `pipeline_runs_service.py`).
- **Settlement idempotency** — `settle_pending_bets()` uses `WHERE id = ? AND result IS NULL` + `SELECT changes()` to prevent race conditions with concurrent settlement processes. Skipped bets are logged at DEBUG level with reason (missing fixture, missing goals/corners/cards, unparseable selection).
- Trained artifacts stored in `ml_model/` directory. After hybrid training, copy base bundles: `cp ml_model/artifacts/b3/b3_base/market_*_bundle.joblib ml_model/artifacts/b3/`.

### Frontend
React 18 + TypeScript + Vite + Tailwind CSS + TanStack React Query + Zustand. Located in `frontend/`.

**Core pages** (product area, `/app/*`):
- **Command Center** (`/app/dashboard`) — pipeline pulse, metric cards, today's picks preview, pipeline timeline. Components in `features/command/components/`.
- **Picks Terminal** (`/app/picks`) — high-density sortable table with slide-in side panel. Two tabs: Value Report (from `/papertrade/value-report`) and Agent War Room (from `/agents/log` or live `/agents/predict`). Components in `features/picks/components/`.
- **Performance Lab** (`/app/rendimiento`) — three tabs: Overview (ROI/CLV/P&L chart/per-market table), Calibration (reliability diagram via Recharts, Brier/ECE), Bet History (paginated/filterable, replaces old `/app/historial`). Components in `features/performance/components/`.

**State management:**
- Zustand stores in `frontend/src/stores/` — `useSystemStore` (pipeline observability, 30s debounce), `usePerformanceStore` (performance metrics, 60s debounce)
- TanStack React Query `QueryClientProvider` in `App.tsx` (default staleTime: 60s)
- Auth context in `frontend/src/context/`, routing in `frontend/src/router/`

**API clients** in `frontend/src/api/`: auth, partidos, apuestas, market, papertrade (includes performance, calibration-report, value-report), pipeline, system, agents (predict + log)

**Design system:** Dark premium theme with glassmorphism (`glass-panel` Tailwind utility), `font-mono` for numerical data, emerald primary accent. CSS variables in `index.css`, extended config in `tailwind.config.js`.

**Admin pages** (`/admin/*`): AdminHome, Partidos, Papertrade/Pipeline, Radar (value signals), System — kept as operational backoffice, separate from product pages.

### Multi-Agent Deliberative System
Located in `backend/agents/`. A hierarchical debate system where multiple agents analyze matches and reach consensus on value bets.
- **Round 1a agents** (run in parallel via `asyncio.gather`): `FormAgent` (B3 XGBoost), `TacticalAgent` (xG/stats heuristics), `MarketAgent` (odds devigging + league baselines), `HistoricalAgent` (H2H win/draw/BTTS rates, confidence scales by sample size)
- **EscalationGate** (`escalation.py`): triggers on edge > 10%, any anomaly flag, or `market_shock=True` (3σ odds movement)
- **Round 2 — ContextAgent** (`context_agent.py`): dispatcher that selects between providers based on `CONTEXT_PROVIDER` env var. Default: `GeminiContextProvider` (Gemini 2.5 Flash with Google Search Grounding). Opt-in: `MervLocalProvider` (`merv_local_provider.py`, llama-cpp-python + GGUF, `CONTEXT_PROVIDER=local`). Both implement `ContextProvider` Protocol (`context_provider.py`). Shared helpers in `context_utils.py` (`clamp()`, `resolve_fixture_metadata()`). Gemini two-step call: (1) search grounding for research (free-form text), (2) structured JSON output — because `response_mime_type="application/json"` and `tools=[GoogleSearch]` are mutually exclusive. Merv uses GBNF grammar for JSON constraint, own prompt without web search references. Both resolve real team names/league via `conn` + `fixture_id`. Returns `ContextInsight` with probability adjustment [-0.5, +0.5]. Effective adjustment = `probability_adjustment * confidence`, hard-capped to ±0.05 (`CONTEXT_ADJ_HARD_CAP` in orchestrator.py) to prevent LLM from overpowering quantitative agents. `MervLocalProvider` is a process-level singleton (ultra-lazy model load, graceful `None` if unavailable). Full architecture: `docs/merv_architecture.md`.
- **ConsensusEngine** (`consensus.py`): multiplicative weighting with EV-Brier track records, ¼ Kelly sizing, 5% max fraction. Aborts on high disagreement (spread > 0.25) or zero-weight agents (epsilon `< 1e-12`, not strict `== 0`). Agreement bonus uses count-and-subtract-self approach (not `p != prediction` float equality). `is_bet` threshold uses epsilon `> 1e-9`.
- **Orchestrator** (`orchestrator.py`): cache check → Round 1a → EscalationGate → Round 1b (pass-through) → Round 2 (ContextAgent if escalated) → ConsensusEngine → cache store. Accepts `market_shock=True` to skip cache and force escalation. Uses `asyncio.Lock` + dedicated write connection to serialize DB writes from concurrent agents.
- **Cache** (`cache.py`): Redis with dynamic TTL based on time-to-kickoff. Key includes odds hash for auto-invalidation. `invalidate_fixture_cache()` deletes all keys for a fixture (used by MarketStreamService).
- **MarketStreamService** (`backend/services/market_stream_service.py`): rolling-window 3σ anomaly detection on odds movements. On shock: invalidates Redis cache + emits `MarketShockEvent` for forced re-evaluation.
- **Schemas** (`schemas.py`): Pydantic v2 with `strict=True`. Key types: `AgentAnalysis`, `ConsensusResult`, `NoBetSignal`, `EscalationDecision`, `ContextInsight`, `DebateSession`.
- **Endpoints**: `GET /agents/predict/{match_id}?market_id=1&decimal_odds=2.10` (live debate, auth required), `GET /agents/log/{fixture_id}` (historical predictions from `agent_predictions_log` table, auth required)

### Docker Deployment
Three-service architecture via `docker-compose.yml`: `avenor-api` (FastAPI + Gunicorn), `redis` (agent/API cache), `caddy` (reverse proxy + SPA + auto-TLS).
- **Caddy** replaces Nginx. Serves frontend static files + reverse-proxies API paths to backend on the same origin. TLS behavior controlled by `SITE_ADDRESS` env var: domain name → Let's Encrypt, `localhost` → self-signed, `:80` → HTTP only.
- **Frontend production build**: `frontend/Dockerfile.prod` — multi-stage Node build → Caddy serves `/srv/frontend`. API routes matched via `@api` Caddy matcher in `frontend/Caddyfile`.
- **Same-origin architecture**: `VITE_API_URL` is not needed in production. `resolveApiBaseUrl()` in `frontend/src/lib/apiClient.ts` defaults to `location.origin`. For local dev without Docker, set `VITE_API_URL=http://localhost:8000` in `frontend/.env.local`.
- **Backend**: Gunicorn with 1 UvicornWorker (SQLite single-writer constraint). `--timeout 120` for ML inference. Non-root `appuser` in container.
- **Redis**: 128MB max, LRU eviction, persists every 60s. Shared by agent debate cache (`debate:` prefix) and API response cache (`apicache:` prefix).
- **Data persistence**: `${DATA_DIR:-./data}/database` bind-mounted to `/app/database`. SQLite WAL files (`-wal`, `-shm`) must be on same filesystem as `.db`.
- **Dev override**: `docker-compose.dev.yml` adds Vite dev server + uvicorn with `--reload` + source bind mounts.
- **Multi-arch**: Images work on ARM64 (Mac Mini M1/M2, RPi) and AMD64 (VPS, Linux). `libgomp1` installed for XGBoost/LightGBM ARM64 support.
- **API port not exposed**: Only Caddy's ports (80/443) are published to host. Backend is on internal Docker network only.

### Database Concurrency
SQLite configured with WAL journal mode and `synchronous=NORMAL` via SQLAlchemy event listener (`backend/database.py`). `connect_args` includes `timeout=20` for concurrent agent queries. Orchestrator uses `asyncio.Lock` to serialize write operations from parallel agents.

### Routers
All FastAPI routers in `backend/routers/`: usuarios, partidos, partidos_admin, apuestas, analisis, market, papertrade, pipeline_control, system, agents.
Auth via JWT (`backend/deps/auth.py`): `get_current_user` (all authenticated), `require_admin` (admin-only).

### Database
SQLAlchemy models in `backend/models.py`: Partido, Usuario, Apuesta, AnalisisIA.
Papertrade tables (paper_bets, prematch_value_signals, fixtures_results, odds_snapshots) are created by pipeline scripts, not by `init_db()`.
`odds_prematch` table has been deprecated and removed — `ensure_odds_snapshots_schema()` drops it automatically.

## Key Conventions

- Python 3.12, venv at `.venv/`
- scikit-learn>=1.8.0 uses `FrozenEstimator` (not `cv="prefit"`)
- xgboost>=3.2.0 required for sklearn 1.8 compatibility
- Calibration: `CalibratedClassifierCV(FrozenEstimator(model), method="sigmoid", cv=2)`
- Tests use `isolated_database` fixture for DB isolation; `conftest.py` guards against accessing the real `database/avenor.db`
- B2-only tests need `monkeypatch.setenv("PAPERTRADE_B3_ARTIFACT_DIR", str(tmp_path / "no_b3"))` to isolate from real B3 artifacts
- Test bookmaker rejection uses bookmaker_id=99 (not 4, since Pinnacle is allowed)
- `load_ft_fixture_rows` filters by `UPPER(status) = 'FT'` — tests must use status="FT"
- Registry error propagation: validation errors take priority over "NOT_FOUND"
- Hyperparam search `_evaluate_single_fold` catches ValueError for tiny calibration sets (falls back to uncalibrated)
- Agent schemas use `strict=True`; cache deserialization uses `model_validate(data, strict=False)` to handle JSON int→enum coercion
- ContextAgent backward compat: `ContextAgent(client=mock)` always routes to Gemini. `ContextAgent(provider="local")` or `CONTEXT_PROVIDER=local` routes to MervLocalProvider singleton. `llama-cpp-python` is never imported at module level (ultra-lazy inside `_load_model()`).
- Agent tests: `fakeredis` for cache tests, `unittest.mock.AsyncMock` for async agent mocking
- API cache tests: inject `fakeredis.FakeRedis(decode_responses=True)` via `api_cache_redis.set_redis_client()`, reset with `reset_redis_client()` in teardown
- `odds_snapshots` test inserts must use `INSERT OR REPLACE` (new UNIQUE constraint without `captured_at_utc` means same-key inserts conflict)
- Kelly fraction comparisons need `abs(k - expected) < 1e-9` due to float precision
- B3 schema versions: `b3_v8` (141 features, current — ELO ratings), `b3_v7` (137 features — 9 leagues), `b3_v6` (135 features — 7 leagues), `b3_v5` (133 features — 5 leagues), `b3_v4` (129 features), `b3_v3` (119 features), `b3_v1` (102 features). Adding features requires bumping schema version, adding `B3_V{old}_FEATURE_NAMES` backwards compat list, and updating `_SCHEMA_CONFIGS` in model registry + all schema dispatch checks (`form_agent.py`, `value_report_service.py`).
- SHAP-pruned models store a feature subset in metadata. The registry validates subset membership (not exact match). Tests mocking `get_market_bundle` must accept `line=None` keyword argument.
- Per-line M5 artifacts: `market_5_line_15_bundle.joblib`, `market_5_line_35_bundle.joblib`. Label keys: `label_market_5_line_15`, `label_market_5_line_35`. Training uses `MARKET_5_LINES` constant from `constants.py`.
- CLV guard: `_build_clv_reduction_map()` in `scripts/papertrade_value_signals.py` — markets with `avg_clv < -0.05` over 50+ settled bets get Kelly reduced by 50%. Constants: `CLV_NEGATIVE_THRESHOLD`, `CLV_MIN_SAMPLE_SIZE`, `CLV_KELLY_REDUCTION_FACTOR`.
- CLV capture for line-based markets (M5, M31, M45, M80): `capture_closing_odds()` uses `_line_for_paper_bet()` to extract the numeric line and filters `odds_snapshots` by `(fixture_id, market_id, selection_key, line, bookmaker_id)`. Without the `line` filter, it matches the wrong closing odds (e.g., Over 1.5 instead of Over 2.5).
- H2H features are confidence-scaled: `build_h2h_features()` multiplies rate features (win_rate, avg_goals) by `min(1, √n/√last_n)`. Tests must account for this scaling factor.
- Frontend routes: login redirects to `/app/dashboard`. `/app/historial` redirects to `/app/rendimiento`. Legacy routes (`/apuestas`, `/analisis`, etc.) redirect via `RoleRedirect` in router.tsx.
- `load_ft_fixture_rows` accepts `max_season: Optional[int]` for OOS training (filters `season <= max_season`). Propagated through `build_b3_feature_dataset` and `train_b3_models.py` CLI (`--max-season`).
- Historical Pinnacle odds sources: `pinnacle_fdc` (opening) and `pinnacle_fdc_close` (closing). Two-source storage avoids UNIQUE constraint conflict (constraint doesn't include `is_closing`).
- `ingest_historical_odds_fdc.py` team matching: static `_FDC_TO_APIFOOTBALL` dict + fuzzy `_normalize_team_name()` (strips prefixes, normalizes umlauts, substring containment). Match by date ±1 day.
- Backtest M31 settlement: `line` in `odds_snapshots` is the home handicap. For away selections, negate the line before passing to `_ah_single_line()`. Quarter-line AH (e.g., -0.25) splits into two half-lines.
- Backtest `--simulate-xbet` uses empirical per-market spreads: M1 +1.95%, M5 -1.61%. Edge calculation always uses Pinnacle fair (devig), execution odds adjusted by spread.
- Backtest uses optimized 3-phase pipeline: (1) pre-build features per league via `build_feature_rows()` in one O(N) pass, (2) batch `predict_proba()` per model, (3) per-fixture edge/Kelly/settle. ~178x faster than per-fixture `build_runtime_feature_vector()` which was O(N²). OOS backtest (4,963 fixtures, 8 leagues) runs in ~28s.
- OOS model artifacts live in `ml_model/artifacts/b3_oos_v8/`. Point backtest via `PAPERTRADE_B3_ARTIFACT_DIR=ml_model/artifacts/b3_oos_v8`.

## Data Backfill & Odds Limitations

- **Fixtures and statistics**: Backfilled for seasons 2020-2025 across 9 leagues (~23,000 fixtures). Stats coverage: Ligue 1 + Brasileirão 100%, Süper Lig + Primeira Liga ~100%, PL/La Liga ~95%, Bundesliga ~92%, Serie A ~88%, Eredivisie ~70% (API-Football max).
- **Historical Pinnacle odds** (from football-data.co.uk): ~210K rows for M1, M5, M31 across 8 European leagues (PL, Bundesliga, La Liga, Serie A, Eredivisie, Ligue 1, Süper Lig, Primeira Liga). Source: `pinnacle_fdc` (opening) and `pinnacle_fdc_close` (closing). Ingested via `scripts/ingest_historical_odds_fdc.py`. Bookmaker ID = 4 (Pinnacle). Brasileirão has no FDC coverage — odds accumulate going-forward via daily pipeline only.
- **Historical odds gap**: API-Football does NOT serve odds for already-played fixtures (`status=FT`). `fetch_historical_odds.py` only works for upcoming/scheduled matches. football-data.co.uk fills this gap for Pinnacle M1/M5/M31 only. No free source exists for historical BTTS (M8), Corners (M45), or Cards (M80) odds.
- **B3 training does NOT require odds** — the model uses form/stats/H2H features only. Odds are used at runtime for edge calculation (model prob vs implied prob), not for training.
- **OOS backtest results** (as of 2026-03-28, b3_v8 with ELO, train 2020-2022, test 2023-2024, 8 leagues with FDC odds): Overall CLV +0.74% (11,138 bets). M1 CLV +1.15%, M5 CLV +1.01%, M31 CLV +0.06%. Per-league CLV: Eredivisie (+1.22%), La Liga (+1.21%), Primeira Liga (+1.00%), Serie A (+0.90%), Süper Lig (+0.80%), Ligue 1 (+0.55%), PL (+0.14%), Bundesliga (+0.11%). Previous b3_v7 baseline: CLV +0.67% (11,483 bets).
- **Pick filters** (OOS-informed): M31 excluded (CLV marginal), Bundesliga excluded (CLV marginal), PL Kelly halved (CLV low). Config in `scripts/papertrade_value_signals.py`: `PICK_EXCLUDED_MARKET_IDS`, `PICK_EXCLUDED_LEAGUE_IDS`, `LEAGUE_KELLY_REDUCTION`. Note: ELO improved Bundesliga and M31 from negative to positive CLV — pick filter review pending after 200+ settled bets.
- **Pick gate hardening** (diagnostic Fase 1): `_fetch_pick_candidates` requires `bookmaker_ref_id != bookmaker_exec_id` (blocks self-referential baselines where model_prob was used as p_ref) and `model_source != 'heuristic_fallback'` (blocks signals without ML model). Both checks are column-aware (safe for test schemas missing these columns). `NULL league_id` is handled correctly in exclusion filters (`league_id IS NULL OR league_id NOT IN (...)`).
- **`prematch_value_signals` and `paper_bets`** have `model_prob`, `line`, `model_source` columns (incremental migration, added Fase 1). `model_prob` stores the XGBoost probability directly; `model_source` is `calibrated_b3`, `calibrated_b2`, `baseline_bookmaker_4`, or `heuristic_fallback`. Kelly sizing in `pick_paper_bets` prefers direct `model_prob` over back-derivation from `ev_market`.
- **Empirical 1xBet vs Pinnacle spread** (1,484 matched pairs): M1 +1.95% (1xBet softer), M5 -1.61% (Pinnacle better for O/U). Implication: execute M1 on 1xBet, M5 on exchanges.
- **Live paper trading** (~42 settled bets): too few for definitive conclusions — need 200+ settled bets per market.

## Environment Variables

| Variable | Purpose | Default |
|---|---|---|
| `SECRET_KEY` | JWT signing (required, rejects weak values) | — |
| `DATABASE_URL` | SQLite connection string | `sqlite:///database/avenor.db` |
| `API_FOOTBALL_KEY` | API-Football API key | — |
| `DATA_SOURCE_MODE` | `api_football` or `free_tier` | `api_football` |
| `ODDS_API_KEY` | The Odds API key (free tier odds) | — |
| `FOOTBALL_DATA_ORG_KEY` | football-data.org API key (free tier fixtures/results) | — |
| `SCHEDULER_ENABLED` | Enable APScheduler pipeline | `false` |
| `ALLOWED_ORIGINS` | CORS origins (JSON array or comma-separated) | `["http://localhost:5173"]` |
| `PIPELINE_LEAGUE_IDS` | Comma-separated league IDs for pipeline | `78` |
| `LEAGUE_ID` | Default league ID for scripts | `78` |
| `SEASON` | Default season for scripts | `2025` |
| `PAPERTRADE_B3_ARTIFACT_DIR` | B3 model artifacts path | `ml_model/artifacts/b3` |
| `REDIS_URL` | Redis connection for agent cache | — (optional, auto-set by docker-compose) |
| `GEMINI_API_KEY` | Google Gemini API key for ContextAgent | — (optional) |
| `CONTEXT_PROVIDER` | Context provider: `gemini` (default) or `local` (Merv) | `gemini` |
| `MERV_MODEL_PATH` | Absolute path to GGUF model file (required if `CONTEXT_PROVIDER=local`) | — |
| `MERV_N_CTX` | Context window size for local model | `2048` |
| `MERV_TEMPERATURE` | Generation temperature for local model | `0.1` |
| `MERV_SEED` | Optional seed for reproducibility (0 is valid, unset = non-deterministic) | — |
| `SITE_ADDRESS` | Caddy TLS: domain (Let's Encrypt), `localhost` (self-signed), `:80` (HTTP) | `localhost` |
| `DATA_DIR` | Host path for database + logs bind mounts | `./data` |
| `HTTP_PORT` | Host port for Caddy HTTP | `80` |
| `HTTPS_PORT` | Host port for Caddy HTTPS | `443` |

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
