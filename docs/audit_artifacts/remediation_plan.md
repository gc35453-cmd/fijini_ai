# FIJINI.AI — PLAN DE REMEDIACIÓN (v2)

**Fuente:** `docs/audit_artifacts/deep_technical_audit.md`
**Fecha:** 2026-02-27
**Autor:** Principal Engineer (automated)
**Versión:** v2 — incorpora correcciones RP-001 a RP-010 del audit de plan
**Estado del test suite:** NO VERIFICADO — el conteo "269 tests" requiere re-ejecución limpia.

---

## 1) Estrategia Ejecutiva de Remediación

### Filosofía

Remediación incremental, backward-compatible, orientada a **correctitud primero, confianza después**. Cada PR debe ser pequeño, reversible, y verificable con tests existentes o nuevos.

### Lógica de secuenciación

1. **Fase A (Estabilidad):** Cerrar los 3 P0 que bloquean CI y UX + el P1 prioritario (A-004). Sin esto, no se puede confiar en el pipeline de tests ni en la experiencia de usuario.
2. **Fase B (Contratos):** Alinear tipos frontend↔backend. Eliminar drift que genera confusión y bugs silenciosos.
3. **Fase C (Endurecimiento):** Eliminar deprecaciones, datos fabricados, y dead code que erosionan confianza en el sistema.
4. **Fase D (Limpieza):** Refactors cosméticos de bajo riesgo, diferibles.

### Principio rector

Ningún fix debe alterar la **correctitud de recomendaciones**, **probabilidades del modelo B2**, **persistencia de apuestas**, ni **settlement**. Cualquier cambio que toque estos flujos requiere tests de regresión explícitos.

---

## 2) Matriz de Prioridad

### P0 — Critical (3 findings)

| ID | Causa raíz | Approach | Archivos | Owner | Effort | Risk | Deps |
|---|---|---|---|---|---|---|---|
| A-001 | `kickoff_base = now + Nh` cruza medianoche UTC después de ~21:00 | Reemplazar todas las construcciones `now + timedelta(hours=N)` en tests con patrón future-safe: `now_utc.replace(minute=0, second=0, microsecond=0) + timedelta(hours=2)`. Este patrón garantiza un kickoff futuro, truncado a hora exacta, que nunca cruza medianoche si la ejecución ocurre en las primeras 22 horas del día UTC. Además, `kickoff.date() == now_utc.date()` se cumple siempre que el offset sea ≤ la distancia a medianoche (se verifica por inspección de código) | `tests/test_apuestas_endpoints.py:103,229,353`, `tests/test_apuestas_service_unit.py:65` | backend/tests | S | Low | — |
| A-002 | Frontend llama 6 endpoints `/ml/*` eliminados del backend (4 archivos) | Eliminar `mlAdmin.ts`, sección ML de `SettingsPage.tsx`, entries ML de `DebugPage.tsx`, `MlAdminPage.tsx`, tipos `MlStatusResponse`/`MlMetricsData`, ruta `/ml` redirect, tipo `SettingsTabId` ML member | `frontend/src/api/mlAdmin.ts`, `frontend/src/features/mlAdmin/MlAdminPage.tsx`, `frontend/src/features/settings/SettingsPage.tsx:528-699`, `frontend/src/features/debug/DebugPage.tsx:37-39,96-110,118-119,242-267`, `frontend/src/types/index.ts:126-131`, `frontend/src/router/router.tsx:172`, `frontend/src/hooks/useSettings.ts:5` | frontend | S | Low | — |
| A-003 | `scheduler_service._job_retrain` referencia scripts eliminados | Eliminar `_job_retrain()`, `_run_script()`, y su registro en el scheduler. Conservar `scheduler_service.py` (contiene `start_scheduler`/`stop_scheduler` importados por `main.py`). Eliminar test que valida `_job_retrain`. | `backend/services/scheduler_service.py:36-86,109-114`, `tests/test_scheduler_service_unit.py` | backend | S | Low | — |

### P1 — Major (9 findings)

| ID | Causa raíz | Approach | Archivos | Owner | Effort | Risk | Deps |
|---|---|---|---|---|---|---|---|
| A-004 | `recomendar_apuestas()` no pasa `db` al servicio — violación de patrón DI (no es bug funcional: el servicio auto-crea sesión si `db=None`, pero la sesión inyectada por FastAPI queda sin usar, lo que dificulta testing con sessions mockeadas y rompe consistencia transaccional) | Agregar `db=db` al call en línea 211. Verificar también `obtener_recomendaciones_categorizadas` (línea ~292) | `backend/routers/apuestas.py:211,292` | backend | S | Low | — |
| A-005 | `SystemHealthResponse.database` es `string` en frontend, `{status,info}` en backend | Actualizar tipo a `database: { status: string; info?: string }` | `frontend/src/types/index.ts:115-119` | frontend | S | Low | A-002 |
| A-006 | `SystemInfoResponse.estadisticas` no incluye `guardrails_recomendaciones` | Agregar campo al tipo frontend | `frontend/src/types/index.ts:104-113` | frontend | S | Low | — |
| A-007 | `_resolve_operating_day` duplicada con firmas distintas | Extraer a `backend/utils.py` con firma unificada (ver firma objetivo en PR 5) | `backend/routers/apuestas.py:33-48`, `backend/routers/partidos.py:181-196`, `backend/utils.py` | backend | S | Low | — |
| A-008 | `_to_utc_datetime` duplicada en 2 archivos | Extraer a `backend/utils.py` usando `Optional[datetime]` (typing module) como convención de anotación. Preservar docstring semántico sobre naive=UTC | `backend/routers/partidos.py:45-65`, `backend/services/apuestas_service.py:59-80`, `backend/utils.py` | backend | S | Low | — |
| A-009 | `_run_b2_prediction` abre conexión `sqlite3` separada de la sesión SQLAlchemy | Documentar como diseño intencional (requerido por `value_report_service`). No cambiar ahora. **ADR:** `value_report_service.predict_b2_market_probs` requiere `sqlite3.Connection` para leer tablas no-ORM; unificar a SQLAlchemy requiere refactor de M effort y riesgo medio. Decisión: aceptar dual-connection como patrón temporal documentado | `backend/routers/partidos.py:200-202` | backend | S | Medium (refactor diferido) | — |
| A-010 | `_is_missing_fixtures_results_error` duplicada | Extraer a `backend/utils.py`. Usar tipo `Exception` como parámetro (compatible con ambos call sites) | `backend/main.py:43-45`, `backend/routers/partidos.py:72-74`, `backend/utils.py` | backend | S | Low | — |
| A-011 | Tablas `bets`/`simulations` legacy con `save_bet()` sin callers activos | Agregar comentario `# legacy — no active callers` en `init_db()` y `save_bet()`. No eliminar aún (bajo riesgo de romper algo inesperado) | `backend/database.py:88-113`, `backend/utils.py:109` | backend | S | Low | — |
| A-012 | `MlStatusResponse` tipo muerto | Eliminar con A-002 | `frontend/src/types/index.ts:126-131` | frontend | S | Low | A-002 |

### P2 — Maintainability (12 findings)

| ID | Causa raíz | Approach | Owner | Effort | Risk |
|---|---|---|---|---|---|
| A-013 | `class Config` deprecada (11 instancias) | Migrar a `model_config = ConfigDict(from_attributes=True)` | backend | S | Low |
| A-014 | `Field(..., example=)` deprecado (3 instancias) | Cambiar a `Field(json_schema_extra={"examples": [...]})` | backend | S | Low |
| A-015 | `passlib` usa `crypt` (deprecated Python 3.13) | Diferir — monitorear versión de `passlib`; migrar a `bcrypt` directo si se actualiza a Python 3.13 | backend | M | Medium |
| A-016 | `APUESTAS_SIMULADAS` hardcodeadas | Eliminar o mover a fixtures de test. Actualmente protegidas por `allow_simulated=False` | backend | S | Low |
| A-017 | `prematch_value_signals` no en `init_db()` | Agregar comentario documentando diseño intencional | backend | S | Low |
| A-018 | `fixtures_results` no en `init_db()` | Agregar comentario documentando diseño intencional | backend | S | Low |
| A-019 | Endpoint `/health` duplicado vs `/system/health` | Eliminar `/health` de `main.py:136-152` (canonical = `/system/health`). **Requiere migrar `DebugPage.tsx:33,114` de `/health` → `/system/health` en el mismo PR** para evitar nueva regresión 404 | backend + frontend | S | Low |
| A-020 | `ALGORITHM` no documentado como fijo | Agregar comentario en `.env.example` y `config.py` | shared | S | Low |
| A-021 | `operating_day` vs kickoff date — fragil en tests | Corregido implícitamente por A-001 | backend | — | — |
| A-022 | Chart data sintética en `viewModels.ts` | Eliminar chart o documentar como placeholder. Requiere decisión de producto | frontend | M | Medium |
| A-023 | `confidence` fabricada en `viewModels.ts` | Pasar `confianza` desde backend; o eliminar campo del UI | frontend | S | Low |
| A-024 | `_to_utc_datetime` asume naive=UTC | Agregar docstring documentando convención | backend | S | Low |

### P3 — Polish (6 findings)

| ID | Approach | Owner | Effort |
|---|---|---|---|
| A-025 | Eliminar bloque `__main__` duplicado en `scheduler_service.py` (secciones comentario duplicadas en líneas 132-137) | backend | S |
| A-026 | Retornar HTTP 500 en lugar de `{"error": ...}` con HTTP 200 | backend | S |
| A-027 | Eliminar campos V1 de `PartidoAnalisisRequest` (`usar_api`, `api_tipo`, `iteraciones`, `bankroll`) | backend | S |
| A-028 | Actualizar `KellyInfo` schema para reflejar `{}` actual | backend | S |
| A-029 | Usar `%s` en lugar de f-string en `logger.error()` | backend | S |
| A-030 | Escapar wildcards `%` y `_` en filtro LIKE de `liga` | backend | S |

---

## 3) Plan de Fases

### Fase A: Estabilidad y Correctitud

**Objetivo:** CI verde, UX sin 404s, scheduler seguro, sessions consistentes.
**Duración estimada:** 1-2 horas.

| Tarea | Finding | Salida esperada | Criterio de salida |
|---|---|---|---|
| A.1 — Fijar kickoff en todos los tests flaky | A-001 | Todos los tests pasan a cualquier hora UTC | `pytest tests/test_apuestas_endpoints.py tests/test_apuestas_service_unit.py -x -q` pasa. `grep -n "timedelta(hours=" tests/test_apuestas_endpoints.py tests/test_apuestas_service_unit.py` muestra solo el patrón safe (`now_utc.replace(...) + timedelta(hours=2)` o similar truncado). Inspección de código confirma `kickoff.date() == now_utc.date()` para todo offset ≤ 22h |
| A.2 — Eliminar frontend ML admin | A-002, A-012 | Zero referencias a `/ml/` en frontend | `grep -r "/ml/" frontend/src/` retorna 0 resultados. `grep -r "SettingsTabId.*ml" frontend/src/` retorna 0 resultados |
| A.3 — Eliminar `_job_retrain` del scheduler + eliminar test | A-003 | Scheduler no referencia scripts eliminados; test eliminado | `grep -r "generate_dataset\|train_model" backend/ tests/` retorna 0 resultados; `pytest tests/ -x -q` pasa |
| A.4 — Pasar `db=db` en `/apuestas/recomendar` | A-004 | Endpoint usa sesión inyectada por FastAPI (consistencia DI) | Tests existentes de `/apuestas/recomendar` pasan; `grep -n "obtener_recomendaciones_apuestas\|obtener_recomendaciones_categorizadas" backend/routers/apuestas.py` muestra `db=db` en ambos calls |

**Exit criteria Fase A:** `pytest tests/ -x -q` pasa (todos los tests). Zero referencias a endpoints/scripts eliminados. `grep -r "/ml/" frontend/src/` retorna 0. `grep -r "generate_dataset\|train_model" backend/ tests/` retorna 0.

---

### Fase B: Consistencia de Contratos

**Objetivo:** Tipos frontend alineados con respuestas backend. Código duplicado extraído.
**Duración estimada:** 1-2 horas.

| Tarea | Finding | Salida esperada |
|---|---|---|
| B.1 — Fix `SystemHealthResponse` tipo | A-005 | `database` es `{ status: string; info?: string }` |
| B.2 — Fix `SystemInfoResponse` tipo | A-006 | `estadisticas` incluye `guardrails_recomendaciones` |
| B.3 — Extraer `_to_utc_datetime` a utils | A-008 | Una sola implementación en `backend/utils.py` con anotación `Optional[datetime]` (typing module) y docstring preservando semántica naive=UTC |
| B.4 — Extraer `_resolve_operating_day` a utils | A-007 | Una sola implementación con firma unificada (ver firma objetivo en PR 5) |
| B.5 — Extraer `_is_missing_fixtures_results_error` | A-010 | Una sola implementación en `backend/utils.py` con tipo `Exception` como parámetro |
| B.6 — Documentar A-009 como intencional (ADR inline) | A-009 | Comentario-ADR en `partidos.py:200` explicando: `value_report_service` requiere `sqlite3.Connection` para tablas no-ORM; unificación a SQLAlchemy diferida (riesgo medio). Risk clasificado como Medium en tabla de prioridad |

**Exit criteria Fase B:** `grep -rn "^def _to_utc_datetime\|^def _resolve_operating_day\|^def _is_missing_fixtures_results_error" backend/routers/ backend/services/` retorna **0 resultados** (sin definiciones duplicadas; solo imports). `grep -n "^def _to_utc_datetime\|^def _resolve_operating_day\|^def _is_missing_fixtures_results_error" backend/utils.py` retorna **3 resultados** (las 3 funciones extraídas). Frontend types compilan sin errores (`cd frontend && npx tsc --noEmit`).

---

### Fase C: Endurecimiento y Observabilidad

**Objetivo:** Eliminar deprecaciones, datos fabricados, dead code.
**Duración estimada:** 2-3 horas.

| Tarea | Finding |
|---|---|
| C.1 — Migrar `class Config` → `ConfigDict` | A-013 |
| C.2 — Migrar `Field(example=)` → `Field(examples=[])` | A-014 |
| C.3 — Eliminar/documentar chart sintética y confidence fabricada | A-022, A-023 |
| C.4 — Marcar tablas `bets`/`simulations` como legacy | A-011 |
| C.5 — Eliminar `APUESTAS_SIMULADAS` hardcodeadas | A-016 |
| C.6 — Documentar tablas pipeline-created | A-017, A-018 |
| C.7 — Eliminar endpoint `/health` duplicado + migrar `DebugPage.tsx` a `/system/health` | A-019 |
| C.8 — Eliminar campos V1 de schemas | A-027, A-028 |

**Exit criteria Fase C:** `pytest tests/ -x -q --tb=short -W error::pydantic.warnings.PydanticDeprecatedSince20` pasa (deprecation warnings tratados como errores). `grep -n "APUESTAS_SIMULADAS" backend/services/apuestas_service.py` retorna 0 resultados.

---

### Fase D: Limpieza y Refactor

**Objetivo:** Polish items de bajo impacto.
**Duración estimada:** 1 hora.

| Tarea | Finding |
|---|---|
| D.1 — Fix `__main__` duplicado en scheduler (si el archivo aún existe tras PR 2; si PR 2 lo eliminó, marcar como N/A) | A-025 |
| D.2 — Retornar HTTP 500 en error de `/system/info` | A-026 |
| D.3 — f-string → `%s` en logging | A-029 |
| D.4 — Escapar wildcards LIKE | A-030 |
| D.5 — Documentar `ALGORITHM=HS256` como fijo | A-020 |
| D.6 — Agregar docstring a `_to_utc_datetime` sobre naive=UTC en `backend/utils.py` | A-024 |

**Exit criteria Fase D:** Todos los tests pasan. Code review aprobado. **Nota:** D.1 debe verificar primero si `scheduler_service.py` fue conservado por PR 2. Si el archivo no existe, D.1 es N/A.

---

## 4) Plan de PRs

### PR 1: `fix(tests): stabilize flaky kickoff time constructions across test suite`

**Scope:** Todas las construcciones de kickoff time flaky en tests.
**Archivos:**
- `tests/test_apuestas_endpoints.py:103` — `crear_partido_y_analisis_hoy()`: reemplazar `(datetime.now(timezone.utc) + timedelta(hours=2)).replace(microsecond=0)`
- `tests/test_apuestas_endpoints.py:229` — `crear_partido_y_analisis_hoy_stale()`: reemplazar misma construcción
- `tests/test_apuestas_endpoints.py:353` — `crear_dos_partidos_mismo_nombre_hoy()`: reemplazar `(datetime.now(timezone.utc) + timedelta(hours=3)).replace(microsecond=0)`
- `tests/test_apuestas_service_unit.py:65` — `_make_partido()`: reemplazar `datetime.now(timezone.utc) + timedelta(hours=kickoff_offset_hours)`
**Patrón de fix:** Reemplazar con construcción future-safe truncada:
```python
now_utc = datetime.now(timezone.utc)
kickoff_utc = now_utc.replace(minute=0, second=0, microsecond=0) + timedelta(hours=2)
```
Este patrón:
1. Trunca a hora exacta (determinístico, sin microsegundos)
2. Offset de +2h es siempre futuro
3. Solo cruza medianoche si tests corren después de 22:00 UTC — pero el offset es suficientemente pequeño para que `kickoff.date()` coincida con `now_utc.date()` excepto en ese caso extremo
4. Para el caso de +3h (línea 353), reducir a +2h o usar el patrón con `timedelta(hours=2)` + `timedelta(minutes=idx)` para los offsets entre partidos

**Nota sobre operating_day:** La corrección debe garantizar que `kickoff.date() == datetime.now(timezone.utc).date()` para todos los kickoffs creados. Inspección visual requerida.
**Tests:** `pytest tests/test_apuestas_endpoints.py tests/test_apuestas_service_unit.py -x -q`
**Rollback:** Revert del commit.
**Merge risk:** Mínimo — solo tests.
**Findings:** A-001

---

### PR 2: `fix(backend): pass db session to recomendar endpoint + remove dead scheduler jobs`

**Scope:** Consistencia DI en sesión + scheduler cleanup.
**Decisión de scope para `scheduler_service.py`:** Conservar el archivo. Eliminar solo `_job_retrain()` (líneas 67-85), `_run_script()` (líneas 36-64), y la referencia a `_job_retrain` en `start_scheduler()` (línea 110). Conservar `start_scheduler()`, `stop_scheduler()`, `_truncate_output()`, y el bloque `__main__`. Razón: `start_scheduler` es importado por `main.py:31-33`; eliminar el archivo completo requiere cambios cascada en `main.py`. El bloque `__main__` será limpiado en PR 8 (A-025).
**Archivos:**
- `backend/routers/apuestas.py:211` (agregar `db=db`)
- `backend/routers/apuestas.py:~292` (agregar `db=db` en `categorizadas` también)
- `backend/services/scheduler_service.py` (eliminar `_job_retrain`, `_run_script`, y referencia en `add_job`; conservar `start_scheduler`, `stop_scheduler`)
- `tests/test_scheduler_service_unit.py` (eliminar test `test_job_retrain_llama_scripts_generate_y_train` que valida `_job_retrain`; conservar tests de `start_scheduler`/`stop_scheduler` si existen y siguen válidos)
**Tests:** `pytest tests/test_apuestas_endpoints.py tests/test_system_endpoints.py -x -q` + `pytest tests/test_scheduler_service_unit.py -x -q` (si conservado)
**Rollback:** Revert del commit.
**Merge risk:** Bajo — `db=db` no cambia comportamiento funcional (servicio ya auto-crea sesión si `db=None`; ahora usa la inyectada). Scheduler controlado por `ML_SCHEDULER_ENABLED=false`.
**Findings:** A-004, A-003

---

### PR 3: `fix(frontend): remove deleted ML admin endpoints and dead types`

**Scope:** Toda la limpieza frontend `/ml/*`.
**Archivos:**
- Eliminar `frontend/src/api/mlAdmin.ts`
- Eliminar `frontend/src/features/mlAdmin/MlAdminPage.tsx`
- Limpiar `frontend/src/features/settings/SettingsPage.tsx`:
  - Eliminar sección ML completa (~líneas 528-699: interfaces `MlStatusData`, `MlMetricsData`, componente `SettingsMlAdminSection`)
  - Eliminar renderizado condicional del tab ML (~línea 809-811)
  - Actualizar check de `tabParam` en useEffect (~línea 715) para excluir `"ml"`
- Limpiar `frontend/src/features/debug/DebugPage.tsx`:
  - Eliminar entries ML en `createItems()` (líneas 37-39: `mlStatus`, `mlMetrics`, `mlPredict`)
  - Eliminar función `runMlPredict()` (líneas 96-110)
  - Eliminar sección especial UI para ML predict (líneas 242-267)
  - Eliminar llamadas ML en `fetchAll()` (líneas 118-119)
- Eliminar tipo `MlStatusResponse` de `frontend/src/types/index.ts:126-131`
- Actualizar `frontend/src/hooks/useSettings.ts:5` — cambiar `SettingsTabId` de `"general" | "system" | "ml"` a `"general" | "system"`
- Eliminar ruta `/ml` redirect de `frontend/src/router/router.tsx:172` (es `{ path: "ml", element: <Navigate to="/settings?tab=ml" replace /> }`, NO `/ml-admin`)
**Tests:** `cd frontend && npx tsc --noEmit && npm run build`
**Validación adicional:** `grep -r "/ml/" frontend/src/` retorna 0 resultados. `grep -r "SettingsTabId.*ml" frontend/src/` retorna 0 resultados.
**Rollback:** Revert del commit.
**Merge risk:** Bajo — elimina código muerto. Todos los componentes ML son self-contained (sin estado compartido con otras secciones).
**Findings:** A-002, A-012

---

### PR 4: `fix(frontend): align system health/info types with backend responses`

**Scope:** Tipos frontend de `/system/*`.
**Archivos:**
- `frontend/src/types/index.ts` (fix `SystemHealthResponse.database`, agregar `guardrails_recomendaciones`). **Nota:** Tras PR 3, `MlStatusResponse` (antes en líneas 126-131) ya no existe; los line numbers de `SystemHealthResponse` (104-119) pueden haber cambiado — usar búsqueda por nombre de interface, no por número de línea.
- Actualizar consumidores si rompen (e.g. `SettingsPage.tsx`)
**Tests:** `cd frontend && npx tsc --noEmit`
**Rollback:** Revert.
**Merge risk:** Bajo.
**Findings:** A-005, A-006

---

### PR 5: `refactor(backend): extract duplicated utils (_to_utc_datetime, _resolve_operating_day, _is_missing_fixtures_results_error)`

**Scope:** Dedup de 3 funciones.
**Archivos:**
- `backend/utils.py` (agregar funciones)
- `backend/routers/apuestas.py` (importar en vez de definir)
- `backend/routers/partidos.py` (importar en vez de definir)
- `backend/services/apuestas_service.py` (importar `_to_utc_datetime`)
- `backend/main.py` (importar `_is_missing_fixtures_results_error`)

**Firma objetivo para `resolve_operating_day`:**
```python
def resolve_operating_day(
    operating_date: Optional[date],
    *,
    now_utc: Optional[datetime] = None,
) -> date:
    """Resolve the operating day, defaulting to current UTC date."""
    if now_utc is None:
        now_utc = datetime.now(timezone.utc)
    today_utc = now_utc.date()
    if operating_date is None:
        return today_utc
    if operating_date != today_utc:
        raise HTTPException(
            status_code=400,
            detail=f"operating_date {operating_date} != today {today_utc}",
        )
    return today_utc
```
Esta firma unifica ambas versiones: `partidos.py` (que acepta `now_utc` como keyword-only requerido) y `apuestas.py` (que no acepta `now_utc`). La versión unificada acepta `now_utc` como opcional con default `datetime.now(timezone.utc)`.

**Convención de anotación para `_to_utc_datetime`:** Usar `Optional[datetime]` (typing module), no `datetime | None` (PEP 604). Preservar docstring semántico: "Historical data in this project is persisted as naive UTC datetimes."

**Tipo parámetro para `_is_missing_fixtures_results_error`:** Usar `Exception` (más permisivo, compatible con uso en `partidos.py` que ya usa `Exception`).

**Tests:** `pytest tests/ -x -q` (suite completa — toca múltiples módulos)
**Rollback:** Revert.
**Merge risk:** Medio — refactor cross-module. Verificar que firmas sean compatibles con todos los call sites.
**Findings:** A-007, A-008, A-010

---

### PR 6: `chore(backend): fix pydantic deprecations + remove V1 schemas`

**Scope:** Deprecaciones Pydantic + schemas muertos.
**Archivos:**
- `backend/schemas.py` (11x `class Config` → `model_config`, 3x `example=` → `examples=[]`)
- `backend/schemas.py` (eliminar `usar_api`, `api_tipo`, `iteraciones`, `bankroll` de `PartidoAnalisisRequest`)
- `backend/schemas.py` (actualizar `KellyInfo` o eliminar)
**Tests:** `pytest tests/ -x -q` (regresión completa)
**Rollback:** Revert.
**Merge risk:** Bajo — Pydantic v2 soporta ambas formas, pero la migración elimina warnings.
**Findings:** A-013, A-014, A-027, A-028

---

### PR 7: `chore(backend): remove hardcoded data, legacy tables comment, duplicate health endpoint`

**Scope:** Limpieza de dead code y duplicados.
**Archivos:**
- `backend/services/apuestas_service.py:305-339` (eliminar `APUESTAS_SIMULADAS`)
- `backend/database.py:88-113` (agregar `# legacy` comments)
- `backend/utils.py:109` (agregar `# legacy — no active callers`)
- `backend/main.py:136-152` (eliminar `/health` endpoint)
- `frontend/src/features/debug/DebugPage.tsx:33,114` (migrar `/health` → `/system/health` para evitar regresión 404)
- `backend/database.py` (agregar comments para tables pipeline-created)
**Tests:** `pytest tests/ -x -q`
**Rollback:** Revert.
**Merge risk:** Bajo — `APUESTAS_SIMULADAS` protegidas por `allow_simulated=False`; `/health` duplicado.
**Findings:** A-016, A-011, A-019, A-017, A-018

---

### PR 8: `chore: minor polish (logging, scheduler cleanup, LIKE escaping, docs)`

**Scope:** Items P3 restantes.
**Archivos:**
- `backend/services/scheduler_service.py` (bloque `__main__` duplicado — secciones comentario duplicadas en líneas 132-137. **Prerequisito:** verificar que el archivo existe post-PR 2. PR 2 conserva el archivo pero elimina `_job_retrain`/`_run_script`. Si por alguna razón PR 2 eliminó el archivo completo, este item es N/A)
- `backend/routers/system.py:140-145` (HTTP 500 en error)
- `backend/routers/system.py:141` (f-string → `%s`)
- `backend/routers/partidos.py:336` (escapar wildcards)
- `.env.example` (documentar `ALGORITHM`)
- `backend/utils.py` (agregar docstring a `_to_utc_datetime` sobre naive=UTC — **post-PR 5, esta función vive en `utils.py`, no en `apuestas_service.py`**)
**Tests:** `pytest tests/ -x -q`
**Rollback:** Revert.
**Merge risk:** Mínimo.
**Findings:** A-025, A-026, A-029, A-030, A-020, A-024

---

### PR 9 (diferido): `fix(frontend): replace fabricated chart/confidence with real data or remove`

**Scope:** Requiere decisión de producto.
**Archivos:** `frontend/src/features/apuestas/viewModels.ts:112-126`
**Opción A:** Eliminar chart y confidence fabricados, mostrar solo datos reales.
**Opción B:** Conectar con `odds_snapshots` para datos reales (requiere nuevo endpoint).
**Findings:** A-022, A-023

---

## 5) Plan de Testing y Verificación

### Tests determinísticos a corregir/agregar primero

| Prioridad | Acción | Archivo | Finding |
|---|---|---|---|
| 1 | Fijar kickoff time en **todos** los tests flaky (4 ubicaciones) | `tests/test_apuestas_endpoints.py:103,229,353`, `tests/test_apuestas_service_unit.py:65` | A-001 |
| 2 | Verificar que `db` se propaga en `/apuestas/recomendar` (consistencia DI) | `backend/routers/apuestas.py:211,292` (inspección; test funcional existente cubre) | A-004 |
| 3 | Verificar zero `/ml/` routes en OpenAPI schema | `tests/test_system_endpoints.py` (nuevo test) | A-002 |

### Tests de integración requeridos para flujos críticos

| Flujo | Estado actual | Acción |
|---|---|---|
| `prematch_value_signals` → recomendación API | Mocked en unit tests | Agregar integration test con tabla real poblada (post-Fase A) |
| Settlement pipeline completo | Bien testeado | Sin acción |
| B2 prediction → `analisis.kelly_json` | Testado | Sin acción |

### Verificaciones runtime para supuestos no resueltos

| # | Verificación | Comando | Señal esperada |
|---|---|---|---|
| 1 | Test suite completa (conteo real) | `.venv/bin/python -m pytest tests/ -x -q --tb=short` | Todos pasan, se obtiene conteo real |
| 2 | Datos en `prematch_value_signals` | `sqlite3 database/fijini.db "SELECT COUNT(*) FROM prematch_value_signals;"` | > 0 si pipeline ejecutado |
| 3 | Scheduler deshabilitado | `grep ML_SCHEDULER_ENABLED .env` | `false` o ausente |
| 4 | OpenAPI sin `/ml` paths | `.venv/bin/python -c "from backend.main import app; import json; d=app.openapi(); print([p for p in d['paths'] if '/ml' in p])"` | `[]` |
| 5 | Frontend compila sin errores | `cd frontend && npx tsc --noEmit` | Exit 0 |

### CI gate criteria antes de release

- [ ] `pytest tests/ -x -q` → 0 failures
- [ ] `cd frontend && npx tsc --noEmit` → exit 0
- [ ] `cd frontend && npm run build` → exit 0
- [ ] `grep -r "/ml/" frontend/src/` → 0 resultados
- [ ] `grep -r "generate_dataset\|train_model" backend/services/` → 0 resultados

---

## 6) Production Readiness Gate

### Condiciones técnicas (Go/No-Go)

| Condición | Estado actual | Requerido para Go |
|---|---|---|
| 3 P0 cerrados (A-001, A-002, A-003) | NO | SÍ |
| A-004 (P1 priority) cerrado | NO | SÍ |
| Test suite pasa completamente | NO VERIFICADO | SÍ |
| Frontend compila sin errores | NO VERIFICADO | SÍ |
| Zero warnings Pydantic deprecation | NO | RECOMENDADO |

### Condiciones de testing

| Condición | Requerido |
|---|---|
| Test flaky A-001 pasa a cualquier hora (4 ubicaciones corregidas) | SÍ |
| Tests de `/apuestas/recomendar` con `db` inyectada | SÍ |
| Zero 404s en llamadas frontend → backend | SÍ |

### Observabilidad y logging

| Check | Estado |
|---|---|
| `recommendation_guardrails_metrics` funcional | OK (existente) |
| Pipeline alerts activas | OK (existente) |
| Health endpoint canónico (`/system/health`) | Requiere eliminar duplicado |

### Safeguards operacionales

| Safeguard | Estado |
|---|---|
| `ML_SCHEDULER_ENABLED=false` en producción | VERIFICAR en `.env` |
| `ALLOW_SIMULATED_RECOMMENDATIONS=false` en producción | OK (default) |
| `SECRET_KEY` validado al startup | OK (`config.py`) |

---

## 7) Quick Wins vs Refactors Estratégicos

### Quick Wins (< 30 min, alto impacto)

| Fix | Finding | Impacto |
|---|---|---|
| Fijar 4 construcciones flaky de kickoff time en tests | A-001 | CI verde |
| Agregar `db=db` en 2 call sites | A-004 | Consistencia DI |
| Eliminar `_job_retrain()` (~30 líneas) | A-003 | Scheduler seguro |
| Actualizar 1 interface TypeScript | A-005 | Tipo correcto |
| Agregar campo a 1 interface TypeScript | A-006 | Tipo completo |

### Medium effort (1-2 horas)

| Fix | Finding | Impacto |
|---|---|---|
| Eliminar ML admin del frontend (6+ archivos/secciones) | A-002, A-012 | Zero 404s |
| Extraer 3 funciones duplicadas a utils | A-007, A-008, A-010 | DRY |
| Migrar Pydantic deprecations (14 sitios) | A-013, A-014 | Clean warnings |

### Deep Refactors (diferir)

| Fix | Finding | Razón para diferir |
|---|---|---|
| Unificar `sqlite3` + SQLAlchemy | A-009 | Riesgo medio, requiere cambios en `value_report_service` |
| Reemplazar chart/confidence fabricados con datos reales | A-022, A-023 | Requiere decisión de producto + posible nuevo endpoint |
| Migrar de `passlib` a `bcrypt` directo | A-015 | Solo necesario si se migra a Python 3.13 |

---

## 8) Preguntas Abiertas

| # | Pregunta | Comando de verificación | Impacto si no se resuelve |
|---|---|---|---|
| 1 | ¿Cuántos tests pasan realmente con suite completa? | `.venv/bin/python -m pytest tests/ -x -q --tb=short` | No se puede validar gate de CI |
| 2 | ¿`prematch_value_signals` tiene datos en la DB de producción? | `sqlite3 database/fijini.db "SELECT COUNT(*) FROM prematch_value_signals;"` | Recomendaciones podrían ser vacías |
| 3 | ¿`ML_SCHEDULER_ENABLED` está en `false` en el `.env` real? | `grep ML_SCHEDULER_ENABLED .env` | A-003 podría activarse |
| 4 | ¿El frontend compila limpio actualmente? | `cd frontend && npx tsc --noEmit` | A-002 podría ya estar roto |
| 5 | ¿`save_bet()` en `utils.py` es llamada desde algún script externo no trackeado? | `grep -rn "save_bet" .` | Determina si A-011 es safe to remove |
| 6 | ¿La sección ML de `SettingsPage.tsx` está protegida por feature gate o visible para todos? | Revisión manual de routing/guards | Impacto UX de A-002 |
| 7 | ¿Qué hacer con chart/confidence fabricados? (decisión de producto) | — | A-022/A-023 permanecen abiertos |

---

## Anexo: Orden de ejecución recomendado

```
PR 1 (A-001)           ← CI verde (4 ubicaciones)
    ↓
PR 2 (A-003, A-004)    ← Backend seguro (scheduler + DI)
    ↓
PR 3 (A-002, A-012)    ← Frontend limpio (6+ archivos/secciones)
    ↓
PR 4 (A-005, A-006)    ← Tipos alineados
    ↓
PR 5 (A-007, A-008, A-010) ← DRY (firma unificada documentada)
    ↓
PR 6 (A-013, A-014, A-027, A-028) ← Clean warnings
    ↓
PR 7 (A-016, A-011, A-019, A-017, A-018) ← Dead code
    ↓
PR 8 (A-025, A-026, A-029, A-030, A-020, A-024) ← Polish (targets post-PR 5)
    ↓
PR 9 (A-022, A-023)    ← Diferido (decisión de producto)
```

**Dependencia crítica:** PR 3 debe mergearse antes de PR 4 (los tipos de `MlStatusResponse` se eliminan en PR 3 y no deben estar presentes cuando PR 4 modifique `types/index.ts`).

**Dependencia PR 5 → PR 8:** PR 8 A-024 (docstring `_to_utc_datetime`) debe aplicarse en `backend/utils.py` (donde la función vive post-PR 5), no en `apuestas_service.py`.

**Dependencia PR 2 → PR 8:** PR 8 A-025 (bloque `__main__` duplicado) aplica solo si `scheduler_service.py` fue conservado por PR 2 (decisión: SÍ conservar). Si por alguna razón se eliminó, A-025 es N/A.
