# Runbook: Pipeline Diario Operativo

## Objetivo

Orquestar el flujo diario de 13 pasos del pipeline papertrade:

1. **ingest_fixtures_results** — ingesta de fixtures y resultados para las ligas configuradas
2. **sync_partidos_table** — sync fixtures_results → partidos (SQLAlchemy)
3. **sync_odds_snapshots** — odds de 1xBet (exec, ID=11) y Pinnacle (ref, ID=4)
4. **prefetch_upcoming_odds** — captura pre-match para fixtures en los próximos 7 días
5. **capture_betfair_odds** — odds de Betfair Exchange (no-fatal, requiere `BETFAIR_APP_KEY`)
6. **compute_value_signals** — ML features + edge signals → `prematch_value_signals`
7. **pick_paper_bets** — selección de picks con adaptive Kelly + guards → `paper_bets`
8. **sync_results_dry_run** — sync resultados (dry run, validación)
9. **sync_results_commit** — sync resultados (commit real)
10. **ingest_fixture_statistics** — estadísticas (xG, shots, corners, cards, possession)
11. **settle_paper_bets** — settlement + EUR bankroll compounding vía `bankroll_ledger`
12. **capture_closing_odds** — backfill closing odds para CLV measurement
13. **check_calibration** — ECE + Brier drift detection, auto-recalibración si hay drift

Todo queda auditado en `pipeline_runs` con estados: `pending`, `running`, `success`, `warning`, `failed`.

## Dual Settlement

Controlado por `PIPELINE_SCHEDULER_TIMES_UTC` (comma-separated, ej: `03:15,23:00`):
- **Primer horario**: pipeline completo (13 pasos)
- **Horarios posteriores**: settle-only (sync_results + settle + capture_clv)

Column `settle_only` (INTEGER DEFAULT 0) en `pipeline_runs` distingue ambos modos.

## Endpoints (admin)

- `POST /pipeline/runs` — lanzar corrida manual
- `GET /pipeline/runs` — listar corridas
- `GET /pipeline/runs/{run_id}` — detalle de corrida
- `GET /pipeline/observability` — métricas de salud del pipeline
- `GET /pipeline/scheduler` — estado del scheduler
- `POST /pipeline/scheduler/start` — iniciar scheduler
- `POST /pipeline/scheduler/stop` — detener scheduler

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

## Scheduler

Variables:
- `PIPELINE_SCHEDULER_ENABLED=true|false`
- `PIPELINE_SCHEDULER_TIMES_UTC=HH:MM[,HH:MM,...]` (primera = full, resto = settle-only)

Comportamiento:
- Encola corridas en los horarios configurados (UTC).
- Idempotencia: si ya existe run `pending/running` para el mismo `operating_day_utc` y modo, se reutiliza.
- Protección contra doble ejecución: worker único + lock global.

## Bankroll y Execution Flow

El pipeline interactúa con el sistema de bankroll EUR:
- **Pick step**: calcula `stake_eur` via adaptive Kelly. Tiers: <€50 → 1/4 Kelly 6% max, <€200 → 1/6 Kelly 4% max, >=€200 → 1/8 Kelly 3% max.
- **Settlement**: compounding via `bankroll_ledger` (append-only). Bets con `execution_status='skipped'` settlan con roi=0, sin impacto en bankroll.
- **Guards**: ruin check (<€0.50), drawdown pause (30% drop → 24h), edge confidence monitor (rolling CLV < -2% → min_edge 5%), CLV guard (Kelly -50% para markets con CLV < -5% sobre 50+ bets).

Endpoints de bankroll:
- `GET /papertrade/bankroll`
- `POST /papertrade/bankroll/deposit`
- `GET /papertrade/bets/pending-execution`
- `POST /papertrade/bets/{id}/confirm`
- `POST /papertrade/bets/{id}/skip`

## Observabilidad

`GET /pipeline/observability` expone:
- `failed_last_run`
- `failed_runs_streak`
- `stale_fixtures_results`
- `matches_for_operating_day`
- `no_matches_for_operating_day`
- `alerts[]`

## Troubleshooting rápido

1. `API_FOOTBALL_KEY` ausente:
   - Falla pasos de ingesta/sync reales.
   - Verificar variable de entorno en backend.

2. Corrida queda en `pending`:
   - Revisar logs de backend.
   - Confirmar que worker está activo.

3. Corrida en `failed`:
   - Revisar `error_message`, `summary.steps[]` del run.
   - Ejecutar `dry_run=true` para diagnóstico sin side effects.

4. Betfair step en `warning`:
   - Non-fatal. Si `BETFAIR_APP_KEY` no está configurado, se skipea silenciosamente.
   - Pipeline continúa con odds de 1xBet/Pinnacle.

5. Warnings de fixtures con IDs de 13 dígitos:
   - Son duplicados del free tier. No afectan funcionalidad.
   - Limpieza: `DELETE FROM fixtures_results WHERE LENGTH(CAST(fixture_id AS TEXT)) > 10`

## Verificación mínima local

```bash
.venv/bin/python -m pytest tests/test_pipeline_control_endpoints.py -x -q --tb=short
.venv/bin/python -m pytest tests/test_pipeline_runs_alerting_integration_unit.py -x -q --tb=short
```
