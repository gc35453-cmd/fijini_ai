# Checklist Ejecutable de Auditoria (Avenor.ai)

## 0) Preparacion

- [ ] Verificar entorno:

```bash
pwd
./.venv/bin/python -V
```

- [ ] Definir ruta DB (si aplica):

```bash
export DB_PATH=database/avenor.db
```

- [ ] Generar snapshot de metricas base:

```bash
./.venv/bin/python scripts/audit_metrics.py \
  --db "${DB_PATH}" \
  --output-json docs/audit_artifacts/latest_audit_report.json \
  --output-md docs/audit_artifacts/latest_audit_report.md
```

---

## 1) Fase 1 - Calidad de Datos

Objetivo: validar cobertura, nulos y freshness.

- [ ] Ejecutar medicion:

```bash
./.venv/bin/python scripts/audit_metrics.py \
  --db "${DB_PATH}" \
  --output-json docs/audit_artifacts/latest_audit_report.json \
  --output-md docs/audit_artifacts/latest_audit_report.md
```

- [ ] Revisar decision Fase 1:

```bash
./.venv/bin/python -c "import json; r=json.load(open('docs/audit_artifacts/latest_audit_report.json')); print(next(p['decision'] for p in r['phases'] if p['fase'].startswith('Fase 1')))"
```

- [ ] Gate de paso:
  - `signals_total >= 1000`
  - `data_coverage >= 98.50%`
  - `null_rate <= 1.00%`
  - `freshness_hours <= 24h`

---

## 2) Fase 2 - Validacion Offline/Backtest

Objetivo: confirmar edge + calibracion en historico.

- [ ] Correr backtest reproducible:

```bash
AUDIT_END_DATE="$(sqlite3 "${DB_PATH}" 'select max(snapshot_date) from prematch_value_signals;')"

./.venv/bin/python scripts/backtest.py \
  --db "${DB_PATH}" \
  --start-date 2026-02-07 \
  --end-date "${AUDIT_END_DATE}" \
  --output docs/audit_artifacts/backtest_latest.json
```

- [ ] Recalcular scorecard de auditoria:

```bash
./.venv/bin/python scripts/audit_metrics.py \
  --db "${DB_PATH}" \
  --output-json docs/audit_artifacts/latest_audit_report.json \
  --output-md docs/audit_artifacts/latest_audit_report.md
```

- [ ] Revisar decision Fase 2:

```bash
./.venv/bin/python -c "import json; r=json.load(open('docs/audit_artifacts/latest_audit_report.json')); print(next(p['decision'] for p in r['phases'] if p['fase'].startswith('Fase 2')))"
```

- [ ] Gate de paso:
  - `offline_bets >= 500`
  - `offline_net_roi >= 3.00%`
  - `offline_hit_rate >= 50.00%`
  - `offline_sharpe >= 0.80`
  - `offline_max_drawdown <= 15.00%`
  - `offline_brier <= 0.220000`
  - `offline_ece <= 0.040000`

---

## 3) Fase 3 - Paper Trading Controlado

Objetivo: validar ejecucion paper y CLV.

- [ ] (Si API local esta activa) capturar cierre + liquidar pendientes:

```bash
curl -sS -X POST "http://localhost:8000/papertrade/settle" \
  -H "Authorization: Bearer ${TOKEN}" \
  -H "Content-Type: application/json"
```

- [ ] Ejecutar E2E controlado en copia de DB (opcional, recomendado para integridad):

```bash
export SNAPSHOT_DATE="$(sqlite3 "${DB_PATH}" 'select max(snapshot_date) from prematch_value_signals;')"

DB_SRC=database/avenor.db \
DB_COPY=/tmp/avenor_e2e.db \
PORT=8001 \
EMAIL=dev@local.com \
PASS=devpass123 \
bash scripts/e2e_papertrade_controlled.sh
```

- [ ] Recalcular scorecard:

```bash
./.venv/bin/python scripts/audit_metrics.py \
  --db "${DB_PATH}" \
  --output-json docs/audit_artifacts/latest_audit_report.json \
  --output-md docs/audit_artifacts/latest_audit_report.md
```

- [ ] Revisar decision Fase 3:

```bash
./.venv/bin/python -c "import json; r=json.load(open('docs/audit_artifacts/latest_audit_report.json')); print(next(p['decision'] for p in r['phases'] if p['fase'].startswith('Fase 3')))"
```

- [ ] Gate de paso:
  - `paper_settled_bets >= 150`
  - `paper_net_roi >= 2.00%`
  - `paper_hit_rate >= 50.00%`
  - `paper_avg_clv >= 0.30%`
  - `paper_beat_close_rate >= 53.00%`
  - `paper_max_drawdown <= 12.00%`
  - `paper_brier <= 0.210000`
  - `paper_ece <= 0.035000`
  - `availability >= 99.00%`
  - `operational_error_rate <= 2.00%`

---

## 4) Fase 4 - Shadow-Live (sin dinero)

Objetivo: validar operacion en tiempo real sin riesgo financiero.

- [ ] Activar recoleccion de health checks:

```bash
./.venv/bin/python scripts/collect_system_health.py \
  --url http://localhost:8000/health \
  --output docs/audit_artifacts/health_checks.csv
```

- [ ] Programar muestreo continuo (cron):

```bash
* * * * * cd /home/gaston/projects/Avenor_ai_web && ./.venv/bin/python scripts/collect_system_health.py --url http://localhost:8000/health --output docs/audit_artifacts/health_checks.csv >> /tmp/avenor_health.log 2>&1
```

- [ ] Implementar fuente shadow dedicada (placeholder actual):
  - Crear tabla `shadow_bets` con `result`, `odd_exec`, `stake`, `model_prob`, `clv`, `latency_ms`.

- [ ] Recalcular scorecard al cierre del periodo shadow:

```bash
./.venv/bin/python scripts/audit_metrics.py \
  --db "${DB_PATH}" \
  --output-json docs/audit_artifacts/latest_audit_report.json \
  --output-md docs/audit_artifacts/latest_audit_report.md
```

- [ ] Gate de paso:
  - `shadow_settled_bets >= 120`
  - `shadow_net_roi >= 1.50%`
  - `shadow_hit_rate >= 50.00%`
  - `shadow_avg_clv >= 0.50%`
  - `shadow_max_drawdown <= 10.00%`
  - `shadow_brier <= 0.205000`
  - `shadow_ece <= 0.030000`
  - `availability >= 99.50%`
  - `operational_error_rate <= 1.00%`
  - `health_latency_p95_ms <= 800ms`

---

## 5) Fase 5 - Dinero Real Limitado

Objetivo: habilitar capital minimo bajo hard-limits.

- [ ] Validar que Fases 1-4 esten en `GO`.
- [ ] Registrar toda apuesta real en tabla con schema auditable (`stake`, `odds`, `pnl`, `model_prob`, `clv`, timestamp).
- [ ] Recalcular scorecard semanal:

```bash
./.venv/bin/python scripts/audit_metrics.py \
  --db "${DB_PATH}" \
  --output-json docs/audit_artifacts/latest_audit_report.json \
  --output-md docs/audit_artifacts/latest_audit_report.md
```

- [ ] Revisar decision Fase 5:

```bash
./.venv/bin/python -c "import json; r=json.load(open('docs/audit_artifacts/latest_audit_report.json')); print(next(p['decision'] for p in r['phases'] if p['fase'].startswith('Fase 5')))"
```

- [ ] Gate de paso:
  - `live_settled_bets >= 100`
  - `live_net_roi >= 0.00%`
  - `live_hit_rate >= 50.00%`
  - `live_avg_clv >= 0.30%`
  - `live_max_drawdown <= 8.00%`
  - `live_brier <= 0.200000`
  - `live_ece <= 0.030000`
  - `availability >= 99.70%`
  - `operational_error_rate <= 0.50%`

---

## Decision Final (regla unica)

- [ ] `NO APTO` si cualquier fase activa queda en `NO-GO` o con metricas hard pendientes.
- [ ] `APTO CON RESTRICCIONES` si Fases 1-3 estan en `GO` y fase 4 esta en cierre controlado sin breaches.
- [ ] `APTO` solo si Fases 1-5 estan en `GO`.
