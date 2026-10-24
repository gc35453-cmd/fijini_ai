# Coding Conventions & Test Gotchas

Rules, patterns, and gotchas for working with the Avenor.ai codebase. For architecture details see [architecture.md](architecture.md).

## Language & Dependencies
- Python 3.12, venv at `.venv/`
- scikit-learn>=1.8.0 uses `FrozenEstimator` (not `cv="prefit"`)
- xgboost>=3.2.0 required for sklearn 1.8 compatibility
- Calibration: `CalibratedClassifierCV(FrozenEstimator(model), method="sigmoid", cv=2)`

## Test Patterns
- Tests use `isolated_database` fixture for DB isolation; `conftest.py` guards against accessing the real `database/avenor.db`
- B2-only tests need `monkeypatch.setenv("PAPERTRADE_B3_ARTIFACT_DIR", str(tmp_path / "no_b3"))` to isolate from real B3 artifacts
- Test bookmaker rejection uses bookmaker_id=99 (not 4, since Pinnacle is allowed)
- `load_ft_fixture_rows` filters by `UPPER(status) = 'FT'` — tests must use status="FT"
- Agent tests: `fakeredis` for cache tests, `unittest.mock.AsyncMock` for async agent mocking
- API cache tests: inject `fakeredis.FakeRedis(decode_responses=True)` via `api_cache_redis.set_redis_client()`, reset with `reset_redis_client()` in teardown
- `odds_snapshots` test inserts must use `INSERT OR REPLACE` (new UNIQUE constraint without `captured_at_utc` means same-key inserts conflict)
- Kelly fraction comparisons need `abs(k - expected) < 1e-9` due to float precision
- Tests with M8/M45/M80 picks need `monkeypatch.setattr("backend.papertrade_scope.SMALL_BANKROLL_THRESHOLD_EUR", 0.0)` to disable small-bankroll market filter (default bankroll=18 EUR < 50 threshold restricts to M1+M5 only)
- Legacy bet tests must INSERT `execution_status = NULL` explicitly — column DEFAULT is `'pending_execution'`, which is not treated as legacy
- Bankroll balance assertions: `abs(x - expected) < 1e-9` due to float precision
- `bankroll_ledger` has no UNIQUE constraint on `(event_type, paper_bet_id)` — idempotency via SELECT guard (SQLite treats NULL as distinct in UNIQUE)
- `STAGE_B_NOTE` = `"stage-b: model EV (no ref bookmaker)"` — exact string match
- Fase 1 test schemas need `bookmaker_ref_id` column for gate tests
- `get_market_bundle` mock: `(market_id, league_id=None, line=None)` — all 3 params required

## Schema Versioning
- B3 schema versions: `b3_v9` (143 features, current — Belgium + Scotland added), `b3_v8` (141 features — 9 leagues + ELO), `b3_v7` (137 features — 9 leagues pre-ELO), `b3_v6` (135 features — 7 leagues), `b3_v5` (133 features — 5 leagues), `b3_v4` (129 features), `b3_v3` (119 features), `b3_v1` (102 features)
- Adding features requires bumping schema version, adding `B3_V{old}_FEATURE_NAMES` backwards compat list, and updating `_SCHEMA_CONFIGS` in model registry + all schema dispatch checks (`form_agent.py`, `value_report_service.py`)
- SHAP-pruned models store a feature subset in metadata. The registry validates subset membership (not exact match). Tests mocking `get_market_bundle` must accept `line=None` keyword argument

## Registry & Model Conventions
- Registry error propagation: validation errors take priority over "NOT_FOUND"
- Hyperparam search `_evaluate_single_fold` catches ValueError for tiny calibration sets (falls back to uncalibrated)
- Agent schemas use `strict=True`; cache deserialization uses `model_validate(data, strict=False)` to handle JSON int→enum coercion
- ContextAgent backward compat: `ContextAgent(client=mock)` always routes to Gemini. `ContextAgent(provider="local")` or `CONTEXT_PROVIDER=local` routes to MervLocalProvider singleton. `llama-cpp-python` is never imported at module level (ultra-lazy inside `_load_model()`)
- Per-line M5 artifacts: `market_5_line_15_bundle.joblib`, `market_5_line_35_bundle.joblib`. Label keys: `label_market_5_line_15`, `label_market_5_line_35`. Training uses `MARKET_5_LINES` constant from `constants.py`

## CLV & Settlement
- CLV guard: `_build_clv_reduction_map()` in `scripts/papertrade_value_signals.py` — markets with `avg_clv < -0.05` over 50+ settled bets get Kelly reduced by 50%. Constants: `CLV_NEGATIVE_THRESHOLD`, `CLV_MIN_SAMPLE_SIZE`, `CLV_KELLY_REDUCTION_FACTOR`
- CLV capture for line-based markets (M5, M31, M45, M80): `capture_closing_odds()` uses `_line_for_paper_bet()` to extract the numeric line and filters `odds_snapshots` by `(fixture_id, market_id, selection_key, line, bookmaker_id)`. Without the `line` filter, it matches the wrong closing odds
- H2H features are confidence-scaled: `build_h2h_features()` multiplies rate features (win_rate, avg_goals) by `min(1, √n/√last_n)`. Tests must account for this scaling factor
- Dual settlement: `pipeline_runs.settle_only` column (INTEGER DEFAULT 0). First scheduled time = full, subsequent = settle-only

## Frontend Conventions
- Frontend routes: login redirects to `/app/dashboard`. `/app/historial` redirects to `/app/rendimiento`. Legacy routes (`/apuestas`, `/analisis`, etc.) redirect via `RoleRedirect` in router.tsx
- `PendingExecutionPanel` component in `frontend/src/features/picks/components/` — confirm/skip UI with odds staleness indicators

## Historical Data
- `load_ft_fixture_rows` accepts `max_season: Optional[int]` for OOS training (filters `season <= max_season`). Propagated through `build_b3_feature_dataset` and `train_b3_models.py` CLI (`--max-season`)
- Historical Pinnacle odds sources: `pinnacle_fdc` (opening) and `pinnacle_fdc_close` (closing). Two-source storage avoids UNIQUE constraint conflict (constraint doesn't include `is_closing`)
- `ingest_historical_odds_fdc.py` team matching: static `_FDC_TO_APIFOOTBALL` dict + fuzzy `_normalize_team_name()` (strips prefixes, normalizes umlauts, substring containment). Match by date ±1 day

## Backtest
- Backtest M31 settlement: `line` in `odds_snapshots` is the home handicap. For away selections, negate the line before passing to `_ah_single_line()`. Quarter-line AH (e.g., -0.25) splits into two half-lines
- Backtest `--simulate-xbet` uses empirical per-market spreads: M1 +1.95%, M5 -1.61%. Edge calculation always uses Pinnacle fair (devig), execution odds adjusted by spread
- Backtest uses optimized 3-phase pipeline: (1) pre-build features per league via `build_feature_rows()` in one O(N) pass, (2) batch `predict_proba()` per model, (3) per-fixture edge/Kelly/settle. This remains dramatically faster than per-fixture `build_runtime_feature_vector()` which was O(N²).
- Current OOS model artifacts live in `ml_model/artifacts/b3_oos_v9/`. Older baseline artifacts remain in `ml_model/artifacts/b3_oos_v8/`
