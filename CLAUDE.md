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
.venv/bin/python scripts/ingest_fixture_statistics.py --season 2024 --league-id 78

# Historical odds backfill (from API-Football)
.venv/bin/python scripts/fetch_historical_odds.py --league-id 78 --season 2024 --dry-run
.venv/bin/python scripts/fetch_historical_odds.py --all-leagues --season 2025

# Agent consensus optimization (Optuna)
.venv/bin/python scripts/optimize_consensus.py --n-trials 50

# Backfill agent predictions for settled fixtures
.venv/bin/python scripts/backfill_predictions.py --league-id 78 --limit 50

# Hybrid training (base model + per-league fine-tune)
.venv/bin/python -m backend.ml.train_b3_models --hybrid --leagues 78,39,140,135,88

# Retrain with Optuna-tuned per-market hyperparams
.venv/bin/python -m backend.ml.train_b3_models --hybrid --leagues 78,39,140,135,88 --use-tuned-params

# SHAP feature importance report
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
- **Power Method** (Logarithmic/Shin-like): Newton-Raphson solver for `sum(p_i^(1/k)) = 1`. Corrects favourite-longshot bias (FLB). Used by default in `MarketAgent` and `value_report_service`.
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
Active for picks: 1, 5, 8, 10, 31. Excluded from picks: 45, 80 (via `PICK_EXCLUDED_MARKET_IDS` — Pinnacle baseline devig only).
Market 10 and 31 derive probabilities from Market 1 model (no dedicated model). Market 5 accepts lines 1.5, 2.5, 3.5.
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
- **Round 2 — ContextAgent** (`context_agent.py`): Gemini 2.5 Flash with Google Search Grounding. Two-step call: (1) search grounding for research (free-form text), (2) structured JSON output — because `response_mime_type="application/json"` and `tools=[GoogleSearch]` are mutually exclusive. Resolves real team names/league via `conn` + `fixture_id` for the search prompt. Returns `ContextInsight` with probability adjustment [-0.5, +0.5]. Effective adjustment = `probability_adjustment * confidence`, hard-capped to ±0.05 (`CONTEXT_ADJ_HARD_CAP` in orchestrator.py) to prevent LLM from overpowering quantitative agents.
- **ConsensusEngine** (`consensus.py`): multiplicative weighting with EV-Brier track records, ¼ Kelly sizing, 5% max fraction. Aborts on high disagreement (spread > 0.25) or zero-weight agents.
- **Orchestrator** (`orchestrator.py`): cache check → Round 1a → EscalationGate → Round 1b (pass-through) → Round 2 (ContextAgent if escalated) → ConsensusEngine → cache store. Accepts `market_shock=True` to skip cache and force escalation. Uses `asyncio.Lock` + dedicated write connection to serialize DB writes from concurrent agents.
- **Cache** (`cache.py`): Redis with dynamic TTL based on time-to-kickoff. Key includes odds hash for auto-invalidation. `invalidate_fixture_cache()` deletes all keys for a fixture (used by MarketStreamService).
- **MarketStreamService** (`backend/services/market_stream_service.py`): rolling-window 3σ anomaly detection on odds movements. On shock: invalidates Redis cache + emits `MarketShockEvent` for forced re-evaluation.
- **Schemas** (`schemas.py`): Pydantic v2 with `strict=True`. Key types: `AgentAnalysis`, `ConsensusResult`, `NoBetSignal`, `EscalationDecision`, `ContextInsight`, `DebateSession`.
- **Endpoints**: `GET /agents/predict/{match_id}?market_id=1&decimal_odds=2.10` (live debate, auth required), `GET /agents/log/{fixture_id}` (historical predictions from `agent_predictions_log` table, auth required)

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
- Agent tests: `fakeredis` for cache tests, `unittest.mock.AsyncMock` for async agent mocking
- API cache tests: inject `fakeredis.FakeRedis(decode_responses=True)` via `api_cache_redis.set_redis_client()`, reset with `reset_redis_client()` in teardown
- `odds_snapshots` test inserts must use `INSERT OR REPLACE` (new UNIQUE constraint without `captured_at_utc` means same-key inserts conflict)
- Kelly fraction comparisons need `abs(k - expected) < 1e-9` due to float precision
- CLV (Closing Line Value): `ln(closing_odds / pick_odds)` — positive = beat the closing line. `capture_closing_odds()` in `scripts/papertrade_value_signals.py` backfills closing odds for all bets with `closing_odds IS NULL` (no result filter). `GET /papertrade/performance` returns CLV metrics.
- Frontend routes: login redirects to `/app/dashboard`. `/app/historial` redirects to `/app/rendimiento`. Legacy routes (`/apuestas`, `/analisis`, etc.) redirect via `RoleRedirect` in router.tsx.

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
| `PAPERTRADE_B2_ARTIFACT_DIR` | B2 model artifacts path | `ml_model/artifacts/b2` |
| `PAPERTRADE_B3_ARTIFACT_DIR` | B3 model artifacts path | `ml_model/artifacts/b3` |
| `REDIS_URL` | Redis connection for agent cache | — (optional) |
| `GEMINI_API_KEY` | Google Gemini API key for ContextAgent | — (optional) |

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
