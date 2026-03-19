# Plan de Auditoria Tecnica + Cuantitativa (Avenor.ai)

Fecha de corte: **2026-03-18**  
Ventana de datos evaluada: **2026-02-07 a 2026-03-16**  
Fuente de evidencia actual: `docs/audit_artifacts/latest_audit_report.json` (generado con `scripts/audit_metrics.py`).

## Resumen Ejecutivo (1 pagina)

Estado actual de habilitacion a dinero real: **NO APTO**.

Motivos de bloqueo (Go/No-Go):
- Fase 1 (Calidad de datos): `NO-GO` por cobertura baja (4.83%), nulos altos (16.16%), y freshness >24h (31.43h).
- Fase 2 (Offline/backtest): `NO-GO` por muestra insuficiente (3 apuestas) y mala calibracion (Brier/ECE fuera de umbral).
- Fase 3 (Paper controlado): `NO-GO` por ROI negativo (-11.16%), hit rate bajo (33.33%), calibracion fuera de umbral y CLV/beat-close medidos pero aun por debajo del gate (0.27% y 13.33%).
- Fase 4 (Shadow-live) y Fase 5 (Real limitado): `NO-GO` por ausencia de `shadow_bets`, health checks persistidos y series historicas reales requeridas.

Decision de riesgo:
- No se recomienda mover capital real hasta cerrar brechas de calidad de datos, calibracion y observabilidad operativa.

Condicion para cambiar a **APTO CON RESTRICCIONES**:
- Fases 1, 2 y 3 en `GO`, con fase 4 en progreso y hard-limits de riesgo activos.

Condicion para cambiar a **APTO**:
- Fases 1 a 5 en `GO`, sin metricas criticas pendientes.

---

## Definiciones y Formulas (metricas obligatorias)

| Metrica | Formula/definicion exacta | Fuente |
| --- | --- | --- |
| ROI neto | `ROI_neto = sum(PnL_i) / sum(Stake_i)` | `scripts/audit_metrics.py` |
| Hit rate | `HitRate = Wins / N_settled` | `scripts/audit_metrics.py` |
| CLV | `CLV_i = ln(Odds_cierre_i / Odds_tomada_i)`; se usa promedio y `% CLV>0` | `paper_bets.clv` |
| Max drawdown | `MaxDD = max_t((PeakEquity_t - Equity_t) / PeakEquity_t)` | `scripts/audit_metrics.py` |
| Sharpe | `Sharpe = mean(r_i) / std(r_i)` con `r_i = retorno por apuesta` | `scripts/audit_metrics.py` |
| Brier score | `Brier = (1/N) * sum((p_i - o_i)^2)` | `scripts/audit_metrics.py` |
| ECE | `ECE = sum_k((n_k/N)*abs(acc_k - conf_k))` | `scripts/audit_metrics.py` |
| Cobertura de datos | `Cobertura = filas_completas / filas_totales` | `prematch_value_signals` |
| Tasa de nulos | `NullRate = celdas_nulas / (filas_totales * campos_monitorizados)` | `prematch_value_signals` |
| Disponibilidad | `Availability = checks_ok / checks_totales` | `docs/audit_artifacts/health_checks.csv` |
| Tasa de errores operativos | `ErrorRate = checks_fail / checks_totales` (fallback: `logs_error/total_logs`) | health log + `logs` |

Nota de robustez:
- Sharpe solo se considera estadisticamente util con muestra suficiente (el gate de tamano minimo bloquea decisiones con N bajo).

---

## Fases, Umbrales Exactos y Criterios Go/No-Go

### Fase 1 - Calidad de Datos
Objetivo:
- Garantizar base de datos apta para medicion cuantitativa confiable.

Umbrales hard (todos obligatorios):
- `signals_total >= 1000`
- `data_coverage >= 98.50%`
- `null_rate <= 1.00%`
- `freshness_hours <= 24.00h`

Go/No-Go:
- `GO` solo si los 4 gates pasan.
- `NO-GO` si falla al menos 1 gate o hay metricas pendientes.

Riesgos principales y mitigaciones:
- Riesgo: gaps de outcomes/calibracion por ingesta incompleta.
- Mitigacion: corrida diaria de pipeline + alerta por freshness >12h.
- Riesgo: columnas criticas nulas (`edge`, `ev_market`, `p_ref_raw`).
- Mitigacion: validacion fail-fast en sync y QA SQL diaria.

### Fase 2 - Validacion Offline/Backtest
Objetivo:
- Verificar edge estadistico y calibracion ex-ante en historico.

Umbrales hard:
- `offline_bets >= 500`
- `offline_net_roi >= 3.00%`
- `offline_hit_rate >= 50.00%`
- `offline_sharpe >= 0.80`
- `offline_max_drawdown <= 15.00%`
- `offline_brier <= 0.220000`
- `offline_ece <= 0.040000`

Go/No-Go:
- `GO` solo si pasan los 7 gates.
- `NO-GO` con cualquier fail/pending.

Riesgos y mitigaciones:
- Riesgo: sobreajuste y leakage temporal.
- Mitigacion: ventanas walk-forward y bloqueo de features post-partido.
- Riesgo: ROI aparente por muestra chica.
- Mitigacion: gate duro de N minimo (>=500) y control de estabilidad por mercado.

### Fase 3 - Paper Trading Controlado
Objetivo:
- Validar ejecucion realista (sin dinero) con friccion operacional y CLV.

Umbrales hard:
- `paper_settled_bets >= 150`
- `paper_net_roi >= 2.00%`
- `paper_hit_rate >= 50.00%`
- `paper_avg_clv >= 0.30%` (en unidades log-equivalentes del script)
- `paper_beat_close_rate >= 53.00%`
- `paper_max_drawdown <= 12.00%`
- `paper_brier <= 0.210000`
- `paper_ece <= 0.035000`
- `availability >= 99.00%`
- `operational_error_rate <= 2.00%`

Go/No-Go:
- `GO` solo si los 10 gates pasan.
- `NO-GO` con cualquier fail/pending.

Riesgos y mitigaciones:
- Riesgo: edge sin ventaja de cierre (CLV <= 0).
- Mitigacion: bloquear picks cuando CLV rolling 14d <= 0.
- Riesgo: drift de calibracion.
- Mitigacion: recalibracion programada y monitoreo Brier/ECE semanal.
- Riesgo: incidentes operativos.
- Mitigacion: health checks por minuto y alarmas por tasa de error.

### Fase 4 - Shadow-Live (sin dinero)
Objetivo:
- Ejecutar el flujo en tiempo real, con decisiones y latencias de produccion, sin exposicion financiera.

Umbrales hard:
- `shadow_settled_bets >= 120`
- `shadow_net_roi >= 1.50%`
- `shadow_hit_rate >= 50.00%`
- `shadow_avg_clv >= 0.50%`
- `shadow_max_drawdown <= 10.00%`
- `shadow_brier <= 0.205000`
- `shadow_ece <= 0.030000`
- `availability >= 99.50%`
- `operational_error_rate <= 1.00%`
- `health_latency_p95_ms <= 800.0`

Go/No-Go:
- `GO` solo si pasan los 10 gates.
- `NO-GO` con cualquier fail/pending.

Riesgos y mitigaciones:
- Riesgo: latencia o falta de sincronizacion de cuotas.
- Mitigacion: SLO p95 + bloqueos automaticos si se supera.
- Riesgo: sesgo por no registrar modo shadow.
- Mitigacion: tabla dedicada `shadow_bets` con trazabilidad completa.

### Fase 5 - Habilitacion Limitada con Dinero Real
Objetivo:
- Activar capital limitado bajo guardrails duros y rollback inmediato.

Umbrales hard:
- `live_settled_bets >= 100`
- `live_net_roi >= 0.00%`
- `live_hit_rate >= 50.00%`
- `live_avg_clv >= 0.30%`
- `live_max_drawdown <= 8.00%`
- `live_brier <= 0.200000`
- `live_ece <= 0.030000`
- `availability >= 99.70%`
- `operational_error_rate <= 0.50%`

Go/No-Go:
- `GO` solo si pasan los 9 gates.
- `NO-GO` con cualquier fail/pending.

Riesgos y mitigaciones:
- Riesgo: perdida rapida por sizing o eventos extremos.
- Mitigacion: limites de stake por apuesta, limite diario y hard stop semanal.
- Riesgo: incidentes de ejecucion en vivo.
- Mitigacion: kill-switch operativo + rollback a paper ante 1 breach critico.

---

## Implementacion Tecnica Reproducible

Comando principal (calcula todas las metricas requeridas y Go/No-Go):

```bash
./.venv/bin/python scripts/audit_metrics.py \
  --db database/avenor.db \
  --output-json docs/audit_artifacts/latest_audit_report.json \
  --output-md docs/audit_artifacts/latest_audit_report.md
```

Backtest offline reproducible (evidencia adicional):

```bash
AUDIT_END_DATE="$(sqlite3 database/avenor.db 'select max(snapshot_date) from prematch_value_signals;')"

./.venv/bin/python scripts/backtest.py \
  --db database/avenor.db \
  --start-date 2026-02-07 \
  --end-date "${AUDIT_END_DATE}" \
  --output docs/audit_artifacts/backtest_latest.json
```

Recoleccion de disponibilidad/errores operativos:

```bash
./.venv/bin/python scripts/collect_system_health.py \
  --url http://localhost:8000/health \
  --output docs/audit_artifacts/health_checks.csv
```

Ejemplo cron (cada minuto):

```bash
* * * * * cd /home/gaston/projects/Avenor_ai_web && ./.venv/bin/python scripts/collect_system_health.py --url http://localhost:8000/health --output docs/audit_artifacts/health_checks.csv >> /tmp/avenor_health.log 2>&1
```

---

## Placeholders de Datos Faltantes y Como Recolectarlos

- `paper_avg_clv`, `paper_beat_close_rate`: **ya medidos**, pero aun debajo de umbral (`0.27%` y `13.33%` con `30` muestras de CLV).
  - Recoleccion: seguir capturando closing odds en cada settling diario (`/papertrade/settle`) para aumentar muestra y monitorear la serie rolling.
- `availability`, `operational_error_rate`, `health_latency_p95_ms`: **pendiente** por ausencia de `docs/audit_artifacts/health_checks.csv`.
  - Recoleccion: activar `scripts/collect_system_health.py` via cron/systemd.
- `shadow_*`: **pendiente** por ausencia de tabla `shadow_bets`.
  - Recoleccion: crear tabla dedicada con columnas minimas: `timestamp`, `fixture_id`, `market_id`, `selection`, `odd_exec`, `stake`, `result`, `model_prob`, `clv`, `latency_ms`.
- `live_*`: **pendiente** por falta de muestras liquidadas en `bets` (actual: 0).
  - Recoleccion: cuando se habilite dinero real, registrar cada trade con schema consistente (stake, odds, pnl, prob, clv, drawdown snapshot).

---

## Tabla Unica: Metrica / Valor Actual / Umbral / Estado

Fuente: `docs/audit_artifacts/latest_audit_report.md` generado el **2026-03-18T03:26Z**.

| Fase | Metrica | Valor actual | Umbral | Estado |
| --- | --- | --- | --- | --- |
| Fase 1 - Calidad de Datos | Senales disponibles | 1926 | >= 1000 | OK |
| Fase 1 - Calidad de Datos | Cobertura de datos completos | 4.83% | >= 98.50% | FAIL |
| Fase 1 - Calidad de Datos | Tasa global de nulos | 16.16% | <= 1.00% | FAIL |
| Fase 1 - Calidad de Datos | Freshness de senales (horas) | 31.43 h | <= 24.00 h | FAIL |
| Fase 2 - Validacion Offline/Backtest | Muestra de apuestas backtest | 3 | >= 500 | FAIL |
| Fase 2 - Validacion Offline/Backtest | ROI neto offline | 60.67% | >= 3.00% | OK |
| Fase 2 - Validacion Offline/Backtest | Hit rate offline | 33.33% | >= 50.00% | FAIL |
| Fase 2 - Validacion Offline/Backtest | Sharpe offline | 0.218004 | >= 0.800000 | FAIL |
| Fase 2 - Validacion Offline/Backtest | Max drawdown offline | 1.93% | <= 15.00% | OK |
| Fase 2 - Validacion Offline/Backtest | Brier score offline | 0.324042 | <= 0.220000 | FAIL |
| Fase 2 - Validacion Offline/Backtest | ECE offline | 0.549045 | <= 0.040000 | FAIL |
| Fase 3 - Paper Trading Controlado | Apuestas liquidadas paper | 42 | >= 150 | FAIL |
| Fase 3 - Paper Trading Controlado | ROI neto paper | -11.16% | >= 2.00% | FAIL |
| Fase 3 - Paper Trading Controlado | Hit rate paper | 33.33% | >= 50.00% | FAIL |
| Fase 3 - Paper Trading Controlado | CLV medio paper | 0.27% | >= 0.30% | FAIL |
| Fase 3 - Paper Trading Controlado | Beat close rate paper | 13.33% | >= 53.00% | FAIL |
| Fase 3 - Paper Trading Controlado | Max drawdown paper | 5.19% | <= 12.00% | OK |
| Fase 3 - Paper Trading Controlado | Brier score paper | 0.236659 | <= 0.210000 | FAIL |
| Fase 3 - Paper Trading Controlado | ECE paper | 0.192522 | <= 0.035000 | FAIL |
| Fase 3 - Paper Trading Controlado | Disponibilidad operacional | pendiente | >= 99.00% | PENDIENTE |
| Fase 3 - Paper Trading Controlado | Tasa de errores operativos | pendiente | <= 2.00% | PENDIENTE |
| Fase 4 - Shadow-Live (sin dinero) | Apuestas shadow liquidadas | pendiente | >= 120 | PENDIENTE |
| Fase 4 - Shadow-Live (sin dinero) | ROI neto shadow | pendiente | >= 1.50% | PENDIENTE |
| Fase 4 - Shadow-Live (sin dinero) | Hit rate shadow | pendiente | >= 50.00% | PENDIENTE |
| Fase 4 - Shadow-Live (sin dinero) | CLV medio shadow | pendiente | >= 0.50% | PENDIENTE |
| Fase 4 - Shadow-Live (sin dinero) | Max drawdown shadow | pendiente | <= 10.00% | PENDIENTE |
| Fase 4 - Shadow-Live (sin dinero) | Brier score shadow | pendiente | <= 0.205000 | PENDIENTE |
| Fase 4 - Shadow-Live (sin dinero) | ECE shadow | pendiente | <= 0.030000 | PENDIENTE |
| Fase 4 - Shadow-Live (sin dinero) | Disponibilidad operacional | pendiente | >= 99.50% | PENDIENTE |
| Fase 4 - Shadow-Live (sin dinero) | Tasa de errores operativos | pendiente | <= 1.00% | PENDIENTE |
| Fase 4 - Shadow-Live (sin dinero) | Latencia p95 de healthcheck | pendiente | <= 800.0 ms | PENDIENTE |
| Fase 5 - Dinero Real Limitado | Apuestas reales liquidadas | 0 | >= 100 | FAIL |
| Fase 5 - Dinero Real Limitado | ROI neto real | pendiente | >= 0.00% | PENDIENTE |
| Fase 5 - Dinero Real Limitado | Hit rate real | pendiente | >= 50.00% | PENDIENTE |
| Fase 5 - Dinero Real Limitado | CLV medio real | pendiente | >= 0.30% | PENDIENTE |
| Fase 5 - Dinero Real Limitado | Max drawdown real | pendiente | <= 8.00% | PENDIENTE |
| Fase 5 - Dinero Real Limitado | Brier score real | pendiente | <= 0.200000 | PENDIENTE |
| Fase 5 - Dinero Real Limitado | ECE real | pendiente | <= 0.030000 | PENDIENTE |
| Fase 5 - Dinero Real Limitado | Disponibilidad operacional | pendiente | >= 99.70% | PENDIENTE |
| Fase 5 - Dinero Real Limitado | Tasa de errores operativos | pendiente | <= 0.50% | PENDIENTE |

---

## Recomendacion Final

**NO APTO**

Justificacion ejecutiva:
- Fases 1, 2 y 3 estan en `NO-GO` con fallas duras de calidad de datos, muestra minima, calibracion y performance paper.
- Fases 4 y 5 no tienen evidencia operativa suficiente para evaluacion de riesgo real.
