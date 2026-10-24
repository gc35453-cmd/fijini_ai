# Architecture

Detailed technical documentation for Avenor.ai internals. For operational commands and quick reference, see [CLAUDE.md](../CLAUDE.md).

## Two-Layer Backend
- **FastAPI app** (`backend/main.py`) with SQLAlchemy ORM for CRUD tables (usuarios, partidos, apuestas, analisis_ia)
- **Raw sqlite3** for papertrade tables (paper_bets, prematch_value_signals, odds_snapshots, fixtures_results, pipeline_runs) — used for savepoint control and batch-insert performance
- Both access the same SQLite file (`database/avenor.db`, configurable via `DATABASE_URL`)

## Odds Data Lake
Single source of truth: `odds_snapshots` table (`backend/services/odds_snapshots_service.py`).
- **UNIQUE constraint**: `(fixture_id, market_id, line, selection_key, provider_selection, bookmaker_id, source)` — no `captured_at_utc`, so each market coordinate has exactly one row per source.
- **`odds_hash`** column (SHA-256[:16] of `f"{odds:.4f}"`) detects actual line movement vs timestamp-only refresh. `persist_odds_snapshots()` has 3-branch logic: insert (new key), update (hash differs = line movement), refresh (hash matches = only update timestamp).
- `compute_odds_hash(odds)` in `odds_snapshots_service.py`.
- Schema migration runs inline in `ensure_odds_snapshots_schema()` — detects old schema, deduplicates via `ROW_NUMBER`, and backfills `odds_hash`.

## API Response Cache
Redis-based (`backend/services/api_cache_redis.py`). Keys: `apicache:` prefix + SHA-256 of `provider|path|params`. Native TTL via `setex()` — no manual purge. Graceful degradation: all functions become no-ops if Redis unavailable. Test injection: `set_redis_client(fakeredis.FakeRedis())` / `reset_redis_client()`.

## Devigging
`backend/devig.py` — two methods for removing bookmaker margin from odds:
- **Power Method** (Logarithmic/Shin-like): Newton-Raphson solver for `sum(p_i^(1/k)) = 1`. Corrects favourite-longshot bias (FLB). Used by default in `MarketAgent` and `value_report_service`. Guard: falls back to proportional devig if `k <= 0` during iteration.
- **Proportional Method**: simple `(1/odds) / overround` — FLB-blind fallback.

## Data Source Modes
Controlled by `DATA_SOURCE_MODE` env var (default: `api_football`):
- **`api_football`** — paid API-Football (v3.football.api-sports.io). Subscription active. Requires `API_FOOTBALL_KEY`.
- **`free_tier`** — free alternatives: football-data.org for fixtures/results, The Odds API for odds. Requires `ODDS_API_KEY` and `FOOTBALL_DATA_ORG_KEY`.

All data ingestion is routed through `backend/services/unified_data_source.py`, which proxies calls to the appropriate provider based on the mode. Free tier provider lives in `backend/services/free_tier_provider/` (football_data_org_client, xbet_scraper, team_mapper).

## Papertrade Pipeline
The core value-betting pipeline runs 13 steps in order:
1. **ingest** — ingest fixtures and results for configured leagues
2. **sync_partidos** — sync fixtures to SQLAlchemy `partidos` table
3. **sync_odds** — fetch odds for target (1xBet=11) and reference (Pinnacle=4) bookmakers
4. **prefetch_upcoming_odds** — capture pre-match odds for fixtures in the next 7 days (builds historical odds data going-forward for CLV analysis and model training)
5. **compute_signals** — `scripts/compute_prematch_value_signals.py` builds ML feature vectors and computes edge signals. Snapshot date validated with 72h tolerance window (`MAX_SNAPSHOT_AGE_DAYS=3`); rejects future dates and dates >3 days old.
6. **pick** — select value bets exceeding edge threshold across all active markets (1, 5, 8, 10, 31), apply adaptive Kelly criterion with EUR bankroll sizing. Guards: ruin check, drawdown pause, edge confidence monitor, small bankroll market focus. Deduplication is per `(fixture_id, market_id)` — independent markets on the same fixture can coexist.
7. **sync_results_dry** — fetch match results (dry run validation)
8. **sync_results_commit** — commit match results
9. **ingest_stats** — ingest fixture statistics (shots, xG, possession, corners)
10. **settle** — settle paper bets against actual results. Skipped bets (execution_status='skipped') get result=0 with no bankroll impact. EUR compounding via `bankroll_ledger` for executed bets. Uses `executed_odds` when user confirmed different odds.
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
Dual settlement schedule: first scheduled time runs full pipeline, subsequent times run settle-only (sync_results + settle + capture_clv). Controlled by `settle_only` column in `pipeline_runs` table and `PIPELINE_SCHEDULER_TIMES_UTC` env var (e.g., `03:15,23:00`).

## EUR Bankroll Compounding
Server-side EUR bankroll persistence with automatic compounding in `bankroll_ledger` table (append-only audit trail). Initialized at `BANKROLL_INITIAL_EUR` (18.0). Key functions in `scripts/papertrade_value_signals.py`:
- `ensure_bankroll_schema(conn)` — creates table + seeds init row (idempotent)
- `get_current_bankroll_eur(conn)` — latest balance from ledger
- `record_bankroll_event(conn, event_type, paper_bet_id, amount_eur)` — append entry, idempotent for settlement events. Balance floors at 0.0.
- `adaptive_kelly_params(bankroll_eur)` — returns (fraction, max_stake) from `KELLY_TIERS`
- `is_drawdown_paused(conn)` — 30% drop from peak → 24h pause (measured from first breach)
- `is_bankroll_ruined(conn)` — balance < `BANKROLL_RUIN_THRESHOLD_EUR` (0.50)

**Adaptive Kelly tiers** (in `papertrade_scope.py`): <€50 → 1/4 Kelly 6% max, <€200 → 1/6 Kelly 4% max, >=€200 → 1/8 Kelly 3% max.
**Edge confidence monitor**: rolling 50-bet CLV < -2% → min_edge raised to 5% (`EDGE_MONITOR_*` constants).
**Small bankroll focus**: <€50 → only M1+M5, prioritize inefficient leagues (Eredivisie, La Liga, Primeira Liga, Süper Lig).
**Execution confirmation**: `paper_bets.execution_status` column: `'pending_execution'` → `'executed'`/`'skipped'`. `executed_odds` stores user-confirmed odds. Skipped bets settle with roi=0, no bankroll impact. Legacy bets (NULL execution_status) treated as executed.
**Odds freshness**: `ODDS_STALE_HOURS` (2.0) — `/bets/pending-execution` response includes `odds_age_hours` and `odds_stale` fields.
**New columns in `paper_bets`**: `stake_eur`, `bankroll_at_pick_eur`, `roi_eur`, `execution_status`, `executed_odds`.
**API endpoints**: `GET /papertrade/bankroll`, `POST /papertrade/bankroll/deposit`, `GET /papertrade/bets/pending-execution`, `POST /papertrade/bets/{id}/confirm`, `POST /papertrade/bets/{id}/skip`.

## Multi-League Support
Configured via `PIPELINE_LEAGUE_IDS` env var (comma-separated, default: `78`).
Supported leagues: Bundesliga (78), Premier League (39), La Liga (140), Serie A (135), Eredivisie (88), Ligue 1 (61), Brasileirão (71), Süper Lig (203), Primeira Liga (94), Jupiler Pro League (144), Premiership (179).
Registry: `backend/league_registry.py` — maps league IDs to name, country, sport_key, fbref_key.
All ingestion scripts accept `--league-id` CLI arg. Pipeline loops over configured leagues for ingest, compute, and calibration steps.

## ML Models
- **B2** (`backend/ml/b2/`) — Legacy XGBoost, 28 features. Artifacts removed; code kept as fallback reference only.
- **B3** (`backend/ml/b3/`) — Enhanced model, 143 features (dual windows 5/10, venue form, streaks, exp-decay, match stats, corner/card-specific stats, H2H, league one-hot for 11 leagues, league-normalized goals, fixture congestion, referee profiles, ELO ratings). Schema `b3_v9`. Supports XGBoost + LightGBM ensemble via `backend/ml/b3/ensemble.py`. Per-market feature selection via `feature_subset` param.
- **ELO ratings** (introduced in `b3_v8`, retained in `b3_v9`) — League-local ELO in `backend/ml/b3/elo.py`. Config: K=20, home_advantage=60, season_reversion=0.67, base_rating=1500. 4 features: `home_elo_rating`, `away_elo_rating`, `diff_elo_rating`, `home_elo_expected_score`. `compute_elo_state()` does single chronological pass saving pre-match snapshots. `resolve_runtime_elo_snapshot()` is side-effect free (never mutates state). `diff_elo_rating` remains a top SHAP driver for M1.
- **Corner/card features** (b3_v4+) — `build_corner_card_features()` in `features.py` computes conceded averages and dominance ratios from opponent stats: `avg_corners_conceded`, `corner_dominance`, `avg_cards_conceded` per team + differentials. Opponent stats populated in `_to_team_view_match()` via `stats_lookup`.
- **Fixture congestion** (b3_v5) — `compute_matches_last_n_days()` counts matches in last 14 days per team. Captures fatigue/fixture pile-up effect.
- **Referee profiles** (b3_v5) — `_build_referee_profiles()` in `dataset.py` aggregates avg yellow cards and avg fouls per referee from historical `fixture_statistics` joined with `fixtures_results.referee_name`. Defaults to 0.0 for unknown referees.
- **Hybrid training** — `--hybrid` flag: base model on all leagues + fine-tune per league. CLI: `python -m backend.ml.train_b3_models --hybrid --leagues 78,39,140,135,88`.
- **SHAP feature pruning** — `--use-shap-features` flag loads per-market feature subsets from `ml_model/shap_reports/` (top 90% cumulative SHAP importance). Models trained with pruned features: M1=85, M5=71, M8=78, M45=94, M80=46. Registry validates features as subset of schema. After adding new features, must retrain WITHOUT `--use-shap-features` first, run `scripts/shap_report_b3.py` to generate new reports, then retrain WITH `--use-shap-features`.
- **Per-line M5 models** — `train_all_markets()` trains dedicated O/U models for lines 1.5 and 3.5 in addition to the 2.5 anchor. Artifacts: `market_5_line_15_bundle.joblib`, `market_5_line_35_bundle.joblib`. Label function: `_label_market_5_line(goals_home, goals_away, line)`.
- **Model registry** (`backend/services/papertrade_b2_model_registry.py`) — tries line-specific → league-specific → b3_v9 → b3_v8 → b3_v7 → b3_v6 → b3_v5 → b3_v4 → b3_v3 → b3_v1 → b2_v1 in priority order. `get_market_bundle(market_id, league_id=None, line=None)`. Validates feature subset membership (not strict equality) for SHAP-pruned models.
- **Calibration** — Platt scaling (sigmoid) or isotonic, both supported. Optuna tunes calibration method. Online recalibration: `backend/ml/b3/recalibration.py`. Auto-triggered by `pipeline_runs_service.py` when drift detected — persists recalibrators with joblib; loaded by `_try_apply_recalibrator()` in `value_report_service.py`. `_try_apply_recalibrator` clamps calibrator output to `[1e-9, 1.0]` before normalization. `load_settled_predictions()` uses `model_prob` column (same domain as recalibrator input) with fallback to `1/fair_odds` for legacy rows.
- **Value report** (`backend/services/value_report_service.py`) — schema-aware dispatch (b2/b3 feature vectors). Schema check includes all B3 versions: `(B3_SCHEMA_VERSION, B3_V7_SCHEMA_VERSION, B3_V6_SCHEMA_VERSION, B3_V5_SCHEMA_VERSION, B3_V4_SCHEMA_VERSION, B3_V3_SCHEMA_VERSION, B3_V1_SCHEMA_VERSION)`.
- **CLV guard** — `_build_clv_reduction_map()` in `scripts/papertrade_value_signals.py` reduces Kelly fraction by 50% for markets with `avg_clv < -0.05` over 50+ settled bets.
- **H2H confidence scaling** — `build_h2h_features()` scales rate-based H2H features by `min(1, √n/√last_n)` so that 1 meeting gets ~45% weight vs 5 meetings at 100%. This prevents thin H2H data from having disproportionate influence.
- **Recalibrator cache** — `_RECALIBRATOR_CACHE` and `_RECALIBRATOR_MISSING` in `value_report_service.py` cache loaded recalibrators in-memory. `clear_recalibrator_cache()` must be called after saving new recalibrators (done automatically in `pipeline_runs_service.py`).
- **Settlement idempotency** — `settle_pending_bets()` uses `WHERE id = ? AND result IS NULL` + `SELECT changes()` to prevent race conditions with concurrent settlement processes. Skipped bets are logged at DEBUG level with reason (missing fixture, missing goals/corners/cards, unparseable selection). EUR bankroll events are also idempotent (SELECT guard on `event_type + paper_bet_id`).
- Trained artifacts stored in `ml_model/` directory. After hybrid training, copy base bundles: `cp ml_model/artifacts/b3/b3_base/market_*_bundle.joblib ml_model/artifacts/b3/`.

## Frontend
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

## Multi-Agent Deliberative System
Located in `backend/agents/`. A hierarchical debate system where multiple agents analyze matches and reach consensus on value bets.
- **Round 1a agents** (run in parallel via `asyncio.gather`): `FormAgent` (B3 XGBoost), `TacticalAgent` (xG/stats heuristics), `MarketAgent` (odds devigging + league baselines), `HistoricalAgent` (H2H win/draw/BTTS rates, confidence scales by sample size)
- **EscalationGate** (`escalation.py`): triggers on edge > 10%, any anomaly flag, or `market_shock=True` (3σ odds movement)
- **Round 2 — ContextAgent** (`context_agent.py`): dispatcher that selects between providers based on `CONTEXT_PROVIDER` env var. Default: `GeminiContextProvider` (Gemini 2.5 Flash with Google Search Grounding). Opt-in: `MervLocalProvider` (`merv_local_provider.py`, llama-cpp-python + GGUF, `CONTEXT_PROVIDER=local`). Both implement `ContextProvider` Protocol (`context_provider.py`). Shared helpers in `context_utils.py` (`clamp()`, `resolve_fixture_metadata()`). Gemini two-step call: (1) search grounding for research (free-form text), (2) structured JSON output — because `response_mime_type="application/json"` and `tools=[GoogleSearch]` are mutually exclusive. Merv uses GBNF grammar for JSON constraint, own prompt without web search references. Both resolve real team names/league via `conn` + `fixture_id`. Returns `ContextInsight` with probability adjustment [-0.5, +0.5]. Effective adjustment = `probability_adjustment * confidence`, hard-capped to ±0.05 (`CONTEXT_ADJ_HARD_CAP` in orchestrator.py) to prevent LLM from overpowering quantitative agents. `MervLocalProvider` is a process-level singleton (ultra-lazy model load, graceful `None` if unavailable). Full architecture: `docs/merv_architecture.md`.
- **ConsensusEngine** (`consensus.py`): multiplicative weighting with EV-Brier track records, 1/4 Kelly sizing, 5% max fraction. Aborts on high disagreement (spread > 0.25) or zero-weight agents (epsilon `< 1e-12`, not strict `== 0`). Agreement bonus uses count-and-subtract-self approach (not `p != prediction` float equality). `is_bet` threshold uses epsilon `> 1e-9`.
- **Orchestrator** (`orchestrator.py`): cache check → Round 1a → EscalationGate → Round 1b (pass-through) → Round 2 (ContextAgent if escalated) → ConsensusEngine → cache store. Accepts `market_shock=True` to skip cache and force escalation. Uses `asyncio.Lock` + dedicated write connection to serialize DB writes from concurrent agents.
- **Cache** (`cache.py`): Redis with dynamic TTL based on time-to-kickoff. Key includes odds hash for auto-invalidation. `invalidate_fixture_cache()` deletes all keys for a fixture (used by MarketStreamService).
- **MarketStreamService** (`backend/services/market_stream_service.py`): rolling-window 3σ anomaly detection on odds movements. On shock: invalidates Redis cache + emits `MarketShockEvent` for forced re-evaluation.
- **Schemas** (`schemas.py`): Pydantic v2 with `strict=True`. Key types: `AgentAnalysis`, `ConsensusResult`, `NoBetSignal`, `EscalationDecision`, `ContextInsight`, `DebateSession`.
- **Endpoints**: `GET /agents/predict/{match_id}?market_id=1&decimal_odds=2.10` (live debate, auth required), `GET /agents/log/{fixture_id}` (historical predictions from `agent_predictions_log` table, auth required)

## Docker Deployment
Three-service architecture via `docker-compose.yml`: `avenor-api` (FastAPI + Gunicorn), `redis` (agent/API cache), `caddy` (reverse proxy + SPA + auto-TLS).
- **Caddy** replaces Nginx. Serves frontend static files + reverse-proxies API paths to backend on the same origin. TLS behavior controlled by `SITE_ADDRESS` env var: domain name → Let's Encrypt, `localhost` → self-signed, `:80` → HTTP only.
- **Frontend production build**: `frontend/Dockerfile.prod` — multi-stage Node build → Caddy serves `/srv/frontend`. API routes matched via `@api` Caddy matcher in `frontend/Caddyfile`.
- **Same-origin architecture**: `VITE_API_URL` is not needed in production. `resolveApiBaseUrl()` in `frontend/src/lib/apiClient.ts` defaults to `location.origin`. For local dev without Docker, set `VITE_API_URL=http://localhost:8000` in `frontend/.env.local`.
- **Backend**: Gunicorn with 1 UvicornWorker (SQLite single-writer constraint). `--timeout 120` for ML inference. Non-root `appuser` in container.
- **Redis**: 128MB max, LRU eviction, persists every 60s. Shared by agent debate cache (`debate:` prefix) and API response cache (`apicache:` prefix).
- **Data persistence**: host `./database` bind-mounted to `/app/database` (canonical path shared by host scripts and the container). Logs use `${DATA_DIR:-./data}/logs` → `/app/logs`. SQLite WAL files (`-wal`, `-shm`) must be on same filesystem as `.db`.
- **Dev override**: `docker-compose.dev.yml` adds Vite dev server + uvicorn with `--reload` + source bind mounts.
- **Multi-arch**: Images work on ARM64 (Mac Mini M1/M2, RPi) and AMD64 (VPS, Linux). `libgomp1` installed for XGBoost/LightGBM ARM64 support.
- **API port not exposed**: Only Caddy's ports (80/443) are published to host. Backend is on internal Docker network only.

## Database Concurrency
SQLite configured with WAL journal mode and `synchronous=NORMAL` via SQLAlchemy event listener (`backend/database.py`). `connect_args` includes `timeout=20` for concurrent agent queries. Orchestrator uses `asyncio.Lock` to serialize write operations from parallel agents.

## Routers
All FastAPI routers in `backend/routers/`: usuarios, partidos, partidos_admin, apuestas, analisis, market, papertrade, pipeline_control, system, agents.
Auth via JWT (`backend/deps/auth.py`): `get_current_user` (all authenticated), `require_admin` (admin-only).

## Database Schema
SQLAlchemy models in `backend/models.py`: Partido, Usuario, Apuesta, AnalisisIA.
Papertrade tables (paper_bets, prematch_value_signals, fixtures_results, odds_snapshots) are created by pipeline scripts, not by `init_db()`.
`odds_prematch` table has been deprecated and removed — `ensure_odds_snapshots_schema()` drops it automatically.
