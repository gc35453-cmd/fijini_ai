# Runbook: Corrida Diaria Operativa

## Objetivo

Orquestar desde backend/UI el flujo diario de:

1. Ingesta de `fixtures_results`.
2. Sync `fixtures_results -> partidos`.
3. Sync de `odds_snapshots`.
4. Cálculo de `prematch_value_signals`.
5. Inserción de picks `paper_bets`.
6. Sync de resultados (`dry_run` + commit).
7. Settlement de apuestas pendientes.

Todo queda auditado en `pipeline_runs` con estados:
- `pending`
- `running`
- `success`
- `failed`

## Endpoints (admin)

- `POST /pipeline/runs`
- `GET /pipeline/runs`
- `GET /pipeline/runs/{run_id}`
- `GET /pipeline/observability`
- `GET /pipeline/scheduler`
- `POST /pipeline/scheduler/start`
- `POST /pipeline/scheduler/stop`

## Lanzar corrida manual

Payload mínimo:

```json
{
  "dry_run": false
}
```

Opcional:
- `operating_day_utc` (`YYYY-MM-DD`, por defecto hoy UTC).
- `force` (si `true`, evita reutilización de corrida `pending/running` para el mismo día+modo).

## Scheduler diario

Variables:
- `PIPELINE_SCHEDULER_ENABLED=true|false`
- `PIPELINE_SCHEDULER_TIME_UTC=HH:MM`

Comportamiento:
- Encola una corrida diaria en UTC.
- Idempotencia: si ya existe run `pending/running` para el mismo `operating_day_utc` y `dry_run`, se reutiliza.
- Protección contra doble ejecución: worker único + lock global.

## Observabilidad

`GET /pipeline/observability` expone:
- `failed_last_run`
- `failed_runs_streak`
- `stale_fixtures_results`
- `matches_for_operating_day`
- `no_matches_for_operating_day`
- `alerts[]`

Alertas esperadas:
- `latest_run_failed`
- `stale_fixtures_results`
- `no_matches_for_operating_day`

## Alertas a canal operativo

El backend evalúa alertas al cerrar cada corrida (`success/failed`) y despacha por canales configurados.

Variables de entorno:
- `PIPELINE_ALERTS_ENABLED=true|false`
- `PIPELINE_ALERT_STALE_AFTER_MINUTES=180`
- `PIPELINE_ALERT_FAILED_RUNS_STREAK=1`
- `PIPELINE_ALERT_MIN_MATCHES_FOR_OPERATING_DAY=1`
- `PIPELINE_ALERT_DEDUP_WINDOW_MINUTES=60`
- `PIPELINE_ALERT_WEBHOOK_URL=` (webhook genérico JSON)
- `PIPELINE_ALERT_SLACK_WEBHOOK_URL=` (Slack Incoming Webhook)
- `PIPELINE_ALERT_SMTP_HOST=`, `PIPELINE_ALERT_SMTP_PORT=587`, `PIPELINE_ALERT_SMTP_USER=`, `PIPELINE_ALERT_SMTP_PASSWORD=`, `PIPELINE_ALERT_SMTP_FROM=`, `PIPELINE_ALERT_SMTP_TO=`, `PIPELINE_ALERT_SMTP_USE_STARTTLS=true`

Comportamiento:
- Se evalúan umbrales sobre `failed_runs_streak`, `stale_fixtures_results` y `matches_for_operating_day`.
- Se evita spam con deduplicación por fingerprint (`PIPELINE_ALERT_DEDUP_WINDOW_MINUTES`).
- Si no hay canales configurados, la evaluación ocurre pero no se envía notificación (`reason=no_channels_sent`).

## Troubleshooting rápido

1. `API_FOOTBALL_KEY` ausente:
- Falla pasos de ingesta/sync reales.
- Verificar variable de entorno en backend.

2. Corrida queda en `pending`:
- Revisar logs de backend.
- Confirmar que worker está activo (endpoint `/pipeline/runs/{id}` no avanza a `running`).

3. Corrida en `failed`:
- Revisar `error_message`, `summary.steps[]` y `logs[]` del run.
- Ejecutar `dry_run=true` para diagnóstico sin side effects.

## Verificación mínima local

```bash
.venv/bin/pytest -q tests/test_pipeline_control_endpoints.py
.venv/bin/pytest -q tests/test_pipeline_alerts_service_unit.py tests/test_pipeline_runs_alerting_integration_unit.py
.venv/bin/pytest -q tests/test_partidos_operational_hardening_integration.py
npm --prefix frontend run test:logic
npm --prefix frontend run test:e2e
npm --prefix frontend run build
```

`npm --prefix frontend run test:e2e` usa `scripts/run_frontend_playwright_e2e.sh` (Firefox + bootstrap local de `libasound` para entornos sin `sudo`).

Si el entorno bloquea red externa y no puede descargar dependencias, ejecutar `npm --prefix frontend run test:logic` como cobertura funcional temporal del panel.

## Validación UI flujo principal (sin módulos avanzados)

Cobertura E2E del flujo:

1. `Partidos` con filtros por defecto (`Hoy UTC`, `Próximos`).
2. Coherencia `Finalizados`/`En vivo` sobre el mismo día operativo.
3. Apertura de `Oportunidades` desde partido (contexto `partidoId`).
4. Ajuste de filtros (`Prob mín`, `Máx`, `Tipo`, `Orden`) y revisión de picks.
5. Registro de apuesta desde detalle y verificación en `Mis Apuestas`.
6. Apertura de detalle de partido y ejecución de `Ejecutar Análisis IA`.

Comando del spec dedicado:

```bash
npx playwright test --config=playwright.config.ts --browser=firefox e2e/main_user_flow.spec.ts
```

Si el entorno usa libs locales de Playwright (sin instalación adicional):

```bash
cd frontend
PLAYWRIGHT_SKIP_VALIDATE_HOST_REQUIREMENTS=1 \
LD_LIBRARY_PATH="$PWD/.playwright-libs/usr/lib/x86_64-linux-gnu:${LD_LIBRARY_PATH:-}" \
npx playwright test --config=playwright.config.ts --browser=firefox e2e/main_user_flow.spec.ts
```
