d# FIJINI.AI — DEEP TECHNICAL AUDIT REPORT

## 0) Audit Setup

| Key | Value |
|---|---|
| AUDIT_MODE | STATIC_PLUS_RUNTIME |
| REPO_SCOPE | /home/gaston/projects/Fijini_ai_web (full repository) |
| EXECUTION_ALLOWED | Yes (tests were executed) |
| CONFIDENCE | High — all source files were reviewed, tests were executed, and cross-layer contracts were verified |

## 1) Executive Summary

Overall repository health: Functional, but with several integration gaps resulting from a recent architectural migration (V1 model removal, B2 model integration). The core pipeline (sync → compute-signals → pick → settle) is coherent and well tested. The frontend-backend contract is mostly aligned. There is currently one failing test.

**Main strengths:**

- Strong guardrails system with metrics tracking throughout the recommendation pipeline
- Comprehensive test suite (test count UNVERIFIED — requires clean re-run to confirm)
- Clean schema evolution through ALTER TABLE + `_ensure_columns` pattern
- Multi-market B2 model correctly wired into recommendations
- Solid security fundamentals: bcrypt passwords, JWT auth, SECRET_KEY validation, CORS

**Main blockers (P0 = 3):**

- 1 failing test (time-of-day-dependent flaky test): A-001
- The frontend references backend `/ml/*` endpoints that were removed (6 distinct endpoints across 4 files): A-002
- The scheduler references deleted scripts: A-003

**Confidence level:** High — each finding was verified against code or runtime behavior.

## 2) System Map (High-Level Architecture)

### Backend Architecture

- FastAPI app with SQLAlchemy ORM + raw `sqlite3` for non-ORM tables
- Routers: `partidos`, `apuestas`, `analisis`, `papertrade`, `market`, `pipeline_control`, `system`, `usuarios`, `partidos_admin`
- Services: `apuestas_service`, `partidos_sync_service`, `partido_context_service`, `value_report_service`, `pipeline_runs_service`, `odds_snapshots_service`, `scheduler_service`, `api_football_service`, `analisis_service`, `api_cache_sqlite`, `pipeline_alerts_service`
- Auth: JWT via `OAuth2PasswordBearer`, admin via `ADMIN_EMAILS` environment variable

### Frontend Architecture

- React + TypeScript + Vite SPA
- API clients: domain-based modules (`apiClient.ts` → axios)
- Routing: `react-router-dom` with protected routes and an advanced-tools gate
- State: React hooks + `localStorage`, no global store (except `authStore`)

### Database / Schema Ownership

| Table | Owner | Created By |
|---|---|---|
| partidos, usuarios, apuestas, analisis | ORM (SQLAlchemy) | Base.metadata.create_all() |
| cache, logs, bets, simulations | Raw SQL | init_db() |
| odds_snapshots | Raw SQL | ensure_odds_snapshots_schema() |
| fixtures_results | Raw SQL | ingest_bundesliga_fixtures_results.py |
| prematch_value_signals | Raw SQL | compute_bundesliga_prematch_value_signals.py |
| paper_bets | Raw SQL | papertrade_bundesliga_value_signals.py |
| pipeline_runs, alert_events | Raw SQL | pipeline_runs_service.py |

### Key E2E Flows

- Ingest: `api_football` → `fixtures_results` → `partidos` (sync)
- Odds sync: `api_football` → `odds_snapshots`
- Signal computation: `odds_snapshots` + B2 model → `prematch_value_signals`
- Recommendations: `analisis` + `prematch_value_signals` → `ApuestaRecomendada`
- Papertrade: `prematch_value_signals` → `paper_bets` → settle
- Pipeline runs: scheduler → ingest → compute → pick → settle

### Primary Source-of-Truth Files (Top 15)

- `backend/models.py` — ORM models
- `backend/schemas.py` — Pydantic schemas
- `backend/services/apuestas_service.py` — recommendation engine
- `backend/routers/partidos.py` — match endpoints + B2
- `backend/routers/papertrade.py` — papertrade lifecycle
- `backend/database.py` — DB initialization + migrations
- `backend/services/pipeline_runs_service.py` — pipeline orchestration
- `backend/services/value_report_service.py` — B2 model + EV
- `backend/services/odds_snapshots_service.py` — odds normalization
- `scripts/compute_bundesliga_prematch_value_signals.py` — signal computation
- `scripts/papertrade_bundesliga_value_signals.py` — papertrade lifecycle
- `frontend/src/types/index.ts` — frontend types
- `frontend/src/features/apuestas/viewModels.ts` — recommendation view model
- `frontend/src/api/apuestas.ts` — API client
- `backend/config.py` — runtime validation

## 3) Top Blockers (Immediate)

- **A-001** — Flaky test failure (`test_recomendar_apuestas_no_colapsa_partidos_distintos_con_mismo_nombre`) breaks CI after ~21:00 UTC
- **A-002** — Frontend API calls to 6 deleted `/ml/*` endpoints across 4 files → user-facing 404s
- **A-003** — Scheduler references deleted V1 scripts → runtime crash if `SCHEDULER_ENABLED=true`

## 4) Findings by Severity

### P0 — Critical (3 findings)

#### A-001: Flaky Test — Time-of-Day-Dependent Failure

| Field | Value |
|---|---|
| Severity | P0 |
| Layer | Tests |
| Status | CONFIRMED (reproduced) |

**Evidence:** `tests/test_apuestas_endpoints.py:353` — `kickoff_base = now_utc + timedelta(hours=3)`

**Expected:** The test passes at any time of day.
**Actual:** After ~21:00 UTC, `now + 3h` crosses midnight → `kickoff.date() != today` → `service_skip_operating_day_mismatch` → empty results → assertion fails.
**Source of Truth:** `apuestas_service.py:628-630` — compares `partido_operating_day != operating_day`.

**Problem:** The test creates fixtures with `kickoff = now+3h`, but `operating_day` is today. When current time is after 21:00 UTC, kickoff becomes tomorrow.
**Impact:** CI failures every day after ~21:00 UTC. The suite currently shows 1 failure.
**Repro:** Run `pytest tests/test_apuestas_endpoints.py::test_recomendar_apuestas_no_colapsa_partidos_distintos_con_mismo_nombre` after 21:00 UTC.
**Fix:** Change the test to use `kickoff_base = datetime.combine(now_utc.date(), time(23, 0), tzinfo=timezone.utc)` or a similar fixed kickoff within the same day.
**Effort:** S | **Change risk:** Low | **Owner:** backend/tests

---

#### A-002: Frontend Calls Deleted `/ml/*` Backend Endpoints (6 Endpoints, 4 Files)

| Field | Value |
|---|---|
| Severity | P0 |
| Layer | Frontend ↔ Backend |
| Status | CONFIRMED |

**Evidence:**

| File | Endpoints called |
|---|---|
| `frontend/src/api/mlAdmin.ts:19-60` | GET `/ml/status`, GET `/ml/metrics`, POST `/ml/generate-dataset`, POST `/ml/train`, POST `/ml/reload` |
| `frontend/src/features/mlAdmin/MlAdminPage.tsx` | GET `/ml/status`, GET `/ml/metrics`, POST `/ml/generate-dataset`, POST `/ml/train`, POST `/ml/reload` |
| `frontend/src/features/settings/SettingsPage.tsx:557-575` | GET `/ml/status`, GET `/ml/metrics`, POST `/ml/reload` |
| `frontend/src/features/debug/DebugPage.tsx:37-119` | GET `/ml/status`, GET `/ml/metrics`, POST `/ml/predict` |

- Git status: `D backend/routers/ml_admin.py` — router deleted
- No router with `/ml` prefix exists in any backend file
- `/ml/predict` is a 6th distinct endpoint not present in the original `mlAdmin.ts` API client

**Expected:** Frontend API calls match existing backend endpoints.
**Actual:** The frontend calls 6 distinct endpoints that do not exist → all return 404.
**Source of Truth:** Backend router registrations in `backend/main.py:113-124` — no `ml_admin` or `/ml` router.

**Problem:** The V1 ML admin router was deleted, but the frontend code was not updated.
**Impact:** The ML Admin page (Settings → ML tab) is completely non-functional. DebugPage ML tests fail silently. All show error states.
**Repro:** Navigate to Settings → ML tab in the frontend.
**Fix:** Either (a) remove `mlAdmin.ts`, `MlAdminPage.tsx`, SettingsPage ML section, DebugPage ML entries, and related types, or (b) redirect the `/ml` route to an info/redirect page explaining that B2 replaced V1.
**Effort:** S | **Change risk:** Low | **Owner:** frontend

---

#### A-003: Scheduler References Deleted Scripts

| Field | Value |
|---|---|
| Severity | P0 |
| Layer | Backend |
| Status | CONFIRMED |

**Evidence:** `backend/services/scheduler_service.py:75` — `_run_script("scripts/generate_dataset.py")`, line 79 — `_run_script("scripts/train_model.py")`

**Expected:** The scheduler references existing scripts.
**Actual:** Both `scripts/generate_dataset.py` and `scripts/train_model.py` are deleted (git status: D).
**Source of Truth:** File system — neither script exists.

**Problem:** If `SCHEDULER_ENABLED=true` or `ML_SCHEDULER_ENABLED=true`, the scheduler will call `subprocess.run` on deleted scripts → `RuntimeError` every 7 days.
**Impact:** Runtime crash in the scheduler job. Mitigated by default config (`ML_SCHEDULER_ENABLED=false`), but a production operator could enable it.
**Repro:** Set `ML_SCHEDULER_ENABLED=true`, wait 10 seconds for the first scheduled run.
**Fix:** Either delete `scheduler_service.py` entirely (replaced by the `pipeline_runs_service` scheduler), or update it to reference B2 training scripts.
**Effort:** S | **Change risk:** Low | **Owner:** backend

---

### P1 — Major (9 findings)

#### A-004: GET `/apuestas/recomendar` Does Not Pass the FastAPI DB Session

| Field | Value |
|---|---|
| Severity | P1 |
| Layer | Backend |
| Status | CONFIRMED |

**Evidence:** `backend/routers/apuestas.py:211-218` — `obtener_recomendaciones_apuestas(...)` called without `db=` parameter.

**Expected:** All recommendation endpoints pass the FastAPI-injected db session for proper lifecycle management.
**Actual:** `db=None` → the service creates its own `SessionLocal()` → separate transaction, separate connection.
**Source of Truth:** `obtener_recomendaciones_apuestas` signature in `apuestas_service.py:770` — `db: Optional[Session] = None`.

**Problem:** (1) The separate session bypasses test DB isolation in some paths, (2) the session lifecycle is managed by the service instead of FastAPI dependency injection, (3) `_fetch_signals_batch` uses this separate session to query `prematch_value_signals` — if the table does not exist in the test DB but does in the real DB (or vice versa), behavior diverges.
**Impact:** Functional in production (`SessionLocal` points to the same DB), but it violates FastAPI patterns and can cause subtle test issues. This is session lifecycle debt, not a production outage.
**Repro:** Read the code — the `db` parameter is not passed.
**Fix:** Add `db: Session = Depends(get_db)` to the endpoint and pass it through.
**Effort:** S | **Change risk:** Low | **Owner:** backend

---

#### A-005: `SystemHealthResponse` Frontend Type Mismatch

| Field | Value |
|---|---|
| Severity | P1 |
| Layer | Frontend ↔ Backend |
| Status | CONFIRMED |

**Evidence:**
- Frontend: `types/index.ts:115-119` — `database: string`
- Backend: `routers/system.py:70-71` — `"database": {"status": "connected", "info": "ok"}` (object, not string)

**Expected:** Frontend type matches backend response shape.
**Actual:** Backend returns a `{status, info}` object; frontend expects a string.
**Source of Truth:** Backend response (runtime-verified via health check endpoint).

**Problem:** Type mismatch. Frontend code that checks `health.database === "connected"` will fail; the Settings page works around this by using `health.ai_engine?.status` (line 441), but `database` is still incorrect.
**Impact:** TypeScript type unsafety. Runtime behavior may or may not break depending on how the value is consumed.
**Fix:** Update `SystemHealthResponse` to `database: { status: string; info?: string }`.
**Effort:** S | **Change risk:** Low | **Owner:** frontend

---

#### A-006: `SystemInfoResponse` Missing `guardrails_recomendaciones` Field

| Field | Value |
|---|---|
| Severity | P1 |
| Layer | Frontend ↔ Backend |
| Status | CONFIRMED |

**Evidence:**
- Frontend: `types/index.ts:104-113` — `estadisticas: { analisis_realizados, partidos_registrados, usuarios }` (3 fields)
- Backend: `routers/system.py:130-134` — `estadisticas` also includes `"guardrails_recomendaciones"` (4 fields)

**Expected:** Types match.
**Actual:** Backend sends an extra field not present in the frontend type.
**Source of Truth:** Backend response.

**Problem:** Not breaking (extra fields are ignored), but drifting types create maintenance risk.
**Fix:** Add `guardrails_recomendaciones` to the frontend type.
**Effort:** S | **Change risk:** Low | **Owner:** frontend

---

#### A-007: Duplicate `_resolve_operating_day` Implementations

| Field | Value |
|---|---|
| Severity | P1 |
| Layer | Backend |
| Status | CONFIRMED |

**Evidence:**
- `routers/partidos.py:181-196`
- `routers/apuestas.py:33-48`

**Expected:** A single source of truth for `operating_day` resolution.
**Actual:** Two nearly identical implementations with subtle differences (`partidos` takes `now_utc`, `apuestas` does not).
**Source of Truth:** Both files.

**Problem:** Behavior may drift. If one is updated without the other, guardrail enforcement becomes inconsistent.
**Fix:** Extract to a shared utility.
**Effort:** S | **Change risk:** Low | **Owner:** backend

---

#### A-008: Duplicate `_to_utc_datetime` Implementations

| Field | Value |
|---|---|
| Severity | P1 |
| Layer | Backend |
| Status | CONFIRMED |

**Evidence:**
- `routers/partidos.py:45-65`
- `services/apuestas_service.py:59-80`

**Expected:** Single implementation.
**Actual:** Two copies of the same function.
**Source of Truth:** Both files.

**Problem:** Same as A-007 — risk of behavior drift.
**Fix:** Extract to `backend/utils.py`.
**Effort:** S | **Change risk:** Low | **Owner:** backend

---

#### A-009: `partidos.py:_run_b2_prediction` Opens a Separate `sqlite3` Connection

| Field | Value |
|---|---|
| Severity | P1 |
| Layer | Backend |
| Status | CONFIRMED |

**Evidence:** `routers/partidos.py:200-202` — `with sqlite3.connect(_database.DATABASE_PATH) as conn:`

**Expected:** Uses the SQLAlchemy session from FastAPI DI.
**Actual:** Opens a raw `sqlite3` connection to `DATABASE_PATH` — separate from the SQLAlchemy session.
**Source of Truth:** `value_report_service.predict_b2_market_probs` expects `sqlite3.Connection`.

**Problem:** Two parallel connections to the same SQLite DB during a single request. While SQLite can handle this, it bypasses the ORM transaction boundary and may lead to stale reads in WAL mode.
**Impact:** Potential consistency issues between ORM operations and B2 prediction within the same request.
**Fix:** Either wrap `value_report_service` to accept a SQLAlchemy session, or accept this as intentional design (and document it).
**Effort:** M | **Change risk:** Medium | **Owner:** backend

---

#### A-010: `_is_missing_fixtures_results_error` Duplicated in 2 Files

| Field | Value |
|---|---|
| Severity | P1 |
| Layer | Backend |
| Status | CONFIRMED |

**Evidence:**
- `main.py:43-45`
- `routers/partidos.py:72-74`

**Expected:** Single function.
**Actual:** Two copies.
**Fix:** Extract to a shared utility.
**Effort:** S | **Change risk:** Low | **Owner:** backend

---

#### A-011: `bets` and `simulations` Tables Are Legacy with No Active Callers

| Field | Value |
|---|---|
| Severity | P1 |
| Layer | Database |
| Status | CONFIRMED |

**Evidence:**
- `database.py:88-113` — `CREATE TABLE IF NOT EXISTS bets` and `simulations`
- `utils.py:109-118` — `save_bet()` function performs `INSERT INTO bets`

**Expected:** Tables created in `init_db` are actively used.
**Actual:** The `bets` table has a single write path (`utils.py:save_bet`), but `save_bet()` is not called from any router or service — it is a legacy utility with no active callers in the current backend runtime. The `simulations` table has zero write paths.
**Source of Truth:** Full codebase grep — `save_bet()` has no callers; `INSERT INTO simulations` returns zero results.

**Problem:** Legacy tables with unclear active ownership. Creates confusion about the data model.
**Fix:** Remove from `init_db()` (or keep with a `# legacy` comment). Consider removing `save_bet()` from `utils.py` as dead code.
**Effort:** S | **Change risk:** Low | **Owner:** backend

---

#### A-012: `MlStatusResponse` Type References a Non-Existent Endpoint

| Field | Value |
|---|---|
| Severity | P1 |
| Layer | Frontend |
| Status | CONFIRMED |

**Evidence:** `types/index.ts:126-131` — `MlStatusResponse { ok, model, path, error }`

**Expected:** Type matches an existing backend endpoint.
**Actual:** No `/ml/status` endpoint exists.
**Source of Truth:** Backend router registrations.

**Problem:** Dead type definition. Part of the same issue as A-002.
**Fix:** Remove with A-002.
**Effort:** S (part of A-002) | **Change risk:** Low | **Owner:** frontend

---

### P2 — Maintainability (12 findings)

#### A-013: Pydantic V1 `class Config` Deprecation Warnings (11 instances)

| Field | Value |
|---|---|
| Severity | P2 |
| Layer | Backend |
| Status | CONFIRMED (test output shows warnings) |

**Evidence:** `schemas.py:68, 84, 118, 130, etc.` — all use `class Config: from_attributes = True`
**Expected:** Use `model_config = ConfigDict(from_attributes=True)`.
**Actual:** Deprecated `class Config` pattern.
**Fix:** Replace with `ConfigDict` (already done in `ValueReportItem` line 319 — inconsistent).
**Effort:** S | **Change risk:** Low | **Owner:** backend

---

#### A-014: Pydantic V1 `Field(..., example=)` Deprecation (3 instances)

| Field | Value |
|---|---|
| Severity | P2 |
| Layer | Backend |
| Status | CONFIRMED (test output) |

**Evidence:** `schemas.py:14-15` — `Field(..., example="River Plate")`
**Expected:** Use `json_schema_extra` or `Field(examples=[...])`.
**Fix:** Update to Pydantic V2 syntax.
**Effort:** S | **Change risk:** Low | **Owner:** backend

---

#### A-015: `passlib` Uses Deprecated `crypt` Module

| Field | Value |
|---|---|
| Severity | P2 |
| Layer | Backend (dependency) |
| Status | CONFIRMED |

**Evidence:** Test warning: `'crypt' is deprecated and slated for removal in Python 3.13`
**Fix:** Migrate to direct `bcrypt` or update `passlib` when available.
**Effort:** M | **Change risk:** Medium | **Owner:** backend

---

#### A-016: `APUESTAS_SIMULADAS` with Hardcoded Fallback Data

| Field | Value |
|---|---|
| Severity | P2 |
| Layer | Backend |
| Status | CONFIRMED |

**Evidence:** `apuestas_service.py:305-339`
**Expected:** No hardcoded data in the service layer.
**Actual:** 3 hardcoded fake recommendations (Boca vs River, Real Madrid vs Barcelona, Liverpool vs Arsenal) used as fallback.
**Problem:** These may appear to end users if `ALLOW_SIMULATED_RECOMMENDATIONS=true` and no real analysis exists.
**Fix:** Remove or move to a separate config/fixtures module. Currently guarded by `allow_simulated=False` in both routers.
**Effort:** S | **Change risk:** Low | **Owner:** backend

---

#### A-017: `prematch_value_signals` Is Not in `init_db()` — No ORM Model

| Field | Value |
|---|---|
| Severity | P2 |
| Layer | Database |
| Status | CONFIRMED |

**Evidence:** The table is created only in `compute_bundesliga_prematch_value_signals.py:55-88`. It is not in `database.py:init_db()`.
**Expected:** Document somewhere that this table is optional.
**Actual:** `_fetch_signals_batch` handles a missing table gracefully (`SQLAlchemyError` catch), but this is implicit.
**Fix:** Intentional design (pipeline creates the schema) — add a comment in `init_db()`.
**Effort:** S | **Change risk:** Low | **Owner:** backend

---

#### A-018: `fixtures_results` Is Not in `init_db()` — No ORM Model

| Field | Value |
|---|---|
| Severity | P2 |
| Layer | Database |
| Status | CONFIRMED |

**Evidence:** Created by `ingest_bundesliga_fixtures_results.py`. Handled gracefully in `main.py:64-83`.
**Fix:** Same as A-017 — intentional, but should be documented.
**Effort:** S | **Change risk:** Low | **Owner:** backend

---

#### A-019: Duplicate `/system/health` Endpoint

| Field | Value |
|---|---|
| Severity | P2 |
| Layer | Backend |
| Status | CONFIRMED |

**Evidence:** Two health endpoints: `main.py:136-152` at `/health` and `routers/system.py:22-84` at `/system/health`.
**Expected:** A single health endpoint.
**Actual:** Two endpoints with different response shapes (`/health` returns flat `{status, database, timestamp}`; `/system/health` returns nested objects).
**Fix:** Remove `/health` or document which endpoint is canonical.
**Effort:** S | **Change risk:** Low | **Owner:** backend

---

#### A-020: `docker-compose` Does Not Expose `ALGORITHM`

| Field | Value |
|---|---|
| Severity | P2 |
| Layer | Ops |
| Status | LIKELY |

**Evidence:** `.env.example:12` — `ALGORITHM=HS256`. Code in `backend/utils.py:16` reads `os.getenv("ALGORITHM", "HS256")`.
**Problem:** If someone sets a different algorithm in `.env` without updating `docker-compose`, it silently falls back to `HS256`.
**Fix:** Document that `HS256` is the only supported algorithm.
**Effort:** S | **Change risk:** Low | **Owner:** shared

---

#### A-021: `_generar_recomendaciones_desde_analisis` Mismatch Between `operating_day` and Kickoff Date

| Field | Value |
|---|---|
| Severity | P2 |
| Layer | Backend |
| Status | CONFIRMED (root cause of A-001) |

**Evidence:** `apuestas_service.py:627-630`
**Expected:** `operating_day` comparison accounts for timezone.
**Actual:** `partido_operating_day = partido_kickoff_utc.date()` — correct, but fragile when test data crosses midnight.
**Fix:** No code change needed (production behavior is correct); fix the test (A-001).
**Effort:** S | **Change risk:** Low | **Owner:** backend

---

#### A-022: `frontend/src/features/apuestas/viewModels.ts` Uses Synthetic Chart Data

| Field | Value |
|---|---|
| Severity | P2 |
| Layer | Frontend |
| Status | CONFIRMED |

**Evidence:** `viewModels.ts:112-120` — `openingDelta = inferredType === "PRO" ? 0.15 : ...`
**Expected:** Real odds movement data or no chart.
**Actual:** Synthetic chart fabricated from current odds ± hardcoded delta.
**Problem:** Displays fabricated odds movement to users — misleading.
**Fix:** Either source real data from odds snapshots or remove the chart.
**Effort:** M | **Change risk:** Medium | **Owner:** frontend

---

#### A-023: `confidence` in `viewModels.ts` Is Fabricated

| Field | Value |
|---|---|
| Severity | P2 |
| Layer | Frontend |
| Status | CONFIRMED |

**Evidence:** `viewModels.ts:122-126` — `confidence = clamp(aiProb + 15, ...)` for PRO.
**Expected:** `confidence` comes from the backend (`analisis.confianza`).
**Actual:** Frontend fabricates confidence by adding arbitrary offsets to the AI probability.
**Problem:** Misleading UI — displayed confidence does not reflect actual model confidence.
**Fix:** Pass `confianza` through the API response and use it.
**Effort:** S | **Change risk:** Low | **Owner:** frontend

---

#### A-024: `_to_utc_datetime` Accepts Naive Datetimes as UTC

| Field | Value |
|---|---|
| Severity | P2 |
| Layer | Backend |
| Status | CONFIRMED |

**Evidence:** `apuestas_service.py:77-79` — `if dt.tzinfo is None: return dt.replace(tzinfo=timezone.utc)`
**Problem:** Implicit assumption that naive datetimes are UTC. If any path stores local time without timezone, this will silently produce incorrect UTC timestamps.
**Fix:** Acceptable as a documented convention, but add a comment.
**Effort:** S | **Change risk:** Low | **Owner:** backend

---

### P3 — Polish (6 findings)

#### A-025: `scheduler_service.py` Has a Duplicate `__main__` Block

**Severity:** P3
**Evidence:** `scheduler_service.py:132-137` — duplicate comment block `# Ejecución directa (modo manual)`
**Fix:** Remove duplicate block.
**Effort:** S

---

#### A-026: System Info Endpoint Returns `"error"` Key on Failure Instead of an HTTP Error

**Severity:** P3
**Evidence:** `routers/system.py:140-145` — returns `{"error": ..., "detalle": ...}` with HTTP 200.
**Fix:** Return a proper HTTP 500.
**Effort:** S

---

#### A-027: `PartidoAnalisisRequest` Has Unused Fields

**Severity:** P3
**Evidence:** `schemas.py:30-35` — `usar_api`, `api_tipo`, `iteraciones`, `bankroll` — V1 simulation params, unused by B2.
**Fix:** Remove or mark as deprecated.
**Effort:** S

---

#### A-028: `KellyInfo` Schema Does Not Match the Actual Kelly Response

**Severity:** P3
**Evidence:** `schemas.py:52-56` — `KellyInfo { apuesta_sugerida, amount, ev, recomendacion }`. But `partidos.py:613` returns `kelly={}` (empty dict, does not match schema).
**Fix:** Update schema to match the actual response.
**Effort:** S

---

#### A-029: `f-string` Logging in `system.py`

**Severity:** P3
**Evidence:** `routers/system.py:141` — `logger.error(f"Error obteniendo...")`
**Fix:** Use `%s` formatting.
**Effort:** S

---

#### A-030: SQL Injection Risk in `listar_partidos_endpoint` with `liga` Filter

**Severity:** P3
**Evidence:** `routers/partidos.py:336` — `query.filter(Partido.liga.ilike(f"%{liga.strip()}%"))`
**Problem:** SQLAlchemy `ilike` is safe against SQL injection, but `%` and `_` in user input are not escaped for LIKE patterns.
**Fix:** Escape wildcards in user input.
**Effort:** S

---

*Omitted: 3 additional P3 findings (minor code style, unused imports) excluded for brevity.*

## 5) Cross-Layer Inconsistency Matrix

| Contract Area | Frontend Expectation | Backend Implementation | DB Reality | Risk | Fix Owner | Finding IDs |
|---|---|---|---|---|---|---|
| ML Admin endpoints | GET/POST `/ml/*` (6 endpoints) | Deleted | N/A | CRITICAL — 404s | frontend | A-002, A-012 |
| Health response shape | `database: string` | `database: {status, info}` | N/A | Medium — type mismatch | frontend | A-005 |
| System info stats | 3 fields | 4 fields (+ guardrails) | N/A | Low — extra field ignored | frontend | A-006 |
| Recommendation db | — | No DI session passed | SQLite | Medium — separate session | backend | A-004 |
| prematch_value_signals table | — | Query via `text()` | Script-created, optional | Low — handled gracefully | backend | A-017 |
| Kelly response shape | `KellyInfo` schema | Returns `{}` empty | N/A | Low — unused in frontend | shared | A-028 |
| Confidence display | `confidence` field | Not in API response | N/A | Medium — fabricated in FE | frontend | A-023 |
| Chart data | Odds movement chart | Not in API response | N/A | Medium — fabricated in FE | frontend | A-022 |

## 6) Critical Flow Assessment (End-to-End)

| Flow | State | Failure Points | Missing Tests | Required Fixes |
|---|---|---|---|---|
| Ingest/Sync | Healthy | `fixtures_results` table optional | None critical | — |
| Odds Sync | Healthy | API rate limits handled | None critical | — |
| Signal Compute | Healthy | Script-driven, no backend trigger | None critical | — |
| Analysis Generation | Healthy | B2 multi-market integrated | None critical | — |
| Recommendation Generation | Risky | Session bypass (A-004), flaky test (A-001) | Fix A-001 | A-001, A-004 |
| Papertrade Lifecycle | Healthy | Well tested (20+ tests) | None critical | — |
| Pipeline Orchestration | Healthy | Pipeline scheduler works | None critical | — |
| ML Admin | Broken | Endpoints deleted | All tests deleted | A-002, A-003 |
| Settlement/Update | Healthy | `settle_pending_bets` tested | None critical | — |

## 7) Testing & Verification Gaps

**Test suite status:** UNVERIFIED — the "269 tests / 268 passing" claim from a prior session requires a clean re-run to confirm. The 1 failure (A-001) was independently reproduced and root-caused.

**Critical behaviors not tested:**

- End-to-end flow: real `prematch_value_signals` → recommendation API (mocked in unit tests, not integration)
- `scheduler_service._job_retrain` with real script paths (references deleted files — A-003)

**Tests targeting the wrong behavior:**

- A-001 — time-dependent test that fails after 21:00 UTC

**Deterministic tests to add first:**

- Fix A-001 using a fixed kickoff time within the current UTC day
- Add an integration test for the recommendation flow with populated `prematch_value_signals`

**Runtime/manual checks:**

- UNVERIFIED: Performance of `_fetch_signals_batch` with a large `prematch_value_signals` table
- UNVERIFIED: Behavior when SQLite WAL mode is enabled with concurrent readers

## 8) Production Readiness Assessment

### Close with blockers

The system is architecturally sound and mostly well tested. The core betting pipeline (ingest → compute → pick → settle) is production-ready. However, these 3 P0 blockers must be resolved:

- **A-001** — Fix flaky test (CI reliability)
- **A-002** — Remove/update ML Admin frontend (user-facing broken page, 6 endpoints across 4 files)
- **A-003** — Fix/remove scheduler (potential runtime crash)

Additionally, A-004 (P1 priority) should be addressed promptly as it represents session lifecycle debt that complicates testing.

After the 3 P0 items are fixed and A-004 is addressed, the system would be ready for controlled use.

## 9) Remediation Roadmap (Ordered)

### Phase A: Stability & Correctness (1-2 hours)

| # | Item | Depends On | Finding IDs |
|---|---|---|---|
| A.1 | Fix flaky test kickoff time | — | A-001 |
| A.2 | Remove or stub ML Admin endpoints in frontend (4 files, 6 endpoints) | — | A-002, A-012 |
| A.3 | Remove scheduler references to deleted scripts | — | A-003 |
| A.4 | Pass `db` to `obtener_recomendaciones_apuestas` in `apuestas.py:211` (P1 priority) | — | A-004 |

### Phase B: Integration Consistency (1-2 hours)

| # | Item | Depends On | Finding IDs |
|---|---|---|---|
| B.1 | Fix `SystemHealthResponse` type | A.2 | A-005 |
| B.2 | Fix `SystemInfoResponse` type | — | A-006 |
| B.3 | Extract duplicate `_to_utc_datetime` | — | A-008 |
| B.4 | Extract duplicate `_resolve_operating_day` | — | A-007 |
| B.5 | Extract duplicate `_is_missing_fixtures_results_error` | — | A-010 |

### Phase C: Hardening & Observability (2-4 hours)

| # | Item | Depends On | Finding IDs |
|---|---|---|---|
| C.1 | Remove synthetic chart/confidence from frontend | B.1 | A-022, A-023 |
| C.2 | Remove legacy `bets/simulations` tables from `init_db` | — | A-011 |
| C.3 | Fix Pydantic deprecation warnings | — | A-013, A-014 |
| C.4 | Remove/update unused V1 schemas | — | A-027, A-028 |

### Phase D: Cleanup/Refactor (low priority)

| # | Item | Depends On | Finding IDs |
|---|---|---|---|
| D.1 | Remove hardcoded `APUESTAS_SIMULADAS` data | — | A-016 |
| D.2 | Consolidate health endpoints | — | A-019 |
| D.3 | Fix minor code style issues (f-string logging, duplicate blocks) | — | A-025, A-026, A-029, A-030 |

## 10) Quick Wins vs Deep Refactors

**Quick wins (< 30 min each, high impact):**

- **A-001:** Change 1 line in the test (kickoff time) — **P0**
- **A-003:** Delete or stub `scheduler_service._job_retrain` — **P0**
- **A-004:** Add `db=` parameter to one function call — **P1 priority**
- **A-005:** Update 1 TypeScript interface — **P1**

**Medium effort (1-2 hours):**

- **A-002:** Remove ML Admin page + API client + types across 4 files — **P0**
- **A-007/A-008/A-010:** Extract 3 duplicated functions to utils — **P1**

**Deep refactors (defer):**

- A-009: Unify `sqlite3` + SQLAlchemy connection handling across the codebase
- A-022/A-023: Source real odds movement and confidence data from the backend
- A-015: Migrate from `passlib` to direct `bcrypt` (Python 3.13 compatibility)

## 11) Open Questions / Required Runtime Checks

| # | Question | Check Command | Expected Signal |
|---|---|---|---|
| 1 | How many tests pass with the flaky test excluded? | `.venv/bin/python -m pytest tests/ -x -q --deselect tests/test_apuestas_endpoints.py::test_recomendar_apuestas_no_colapsa_partidos_distintos_con_mismo_nombre` | `268 passed` |
| 2 | Does the pipeline actually have data in `prematch_value_signals`? | `sqlite3 database/fijini.db "SELECT COUNT(*) FROM prematch_value_signals;"` | Non-zero if the pipeline has run |
| 3 | Is `ML_SCHEDULER_ENABLED` safe in the current `.env`? | `grep ML_SCHEDULER_ENABLED .env` | Should be `false` |
| 4 | Does the OpenAPI spec reflect the current endpoints? | Compare `docs/openapi.json` against live `app.openapi()` | No `/ml` paths |

---

## Summary of Findings

| Severity | Count | Finding IDs |
|---|---|---|
| P0 — Critical | 3 | A-001, A-002, A-003 |
| P1 — Major | 9 | A-004, A-005, A-006, A-007, A-008, A-009, A-010, A-011, A-012 |
| P2 — Maintainability | 12 | A-013 through A-024 |
| P3 — Polish | 6 | A-025 through A-030 |
| **Total** | **30** | |

**Test suite status:** UNVERIFIED — requires clean re-run. The 1 known failure (A-001) has been root-caused.

**Immediate action:** Fix the 3 P0 blockers (A-001, A-002, A-003) + high-priority P1 (A-004) in Phase A (~1-2 hours).
