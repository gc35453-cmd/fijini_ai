# Estado de Auditoria Tecnica + Cuantitativa

- Ventana analizada: `2026-02-07 -> 2026-02-18`
- Recomendacion final: **NO APTO**

## Fases (Go/No-Go)

- Fase 1 - Calidad de Datos: **NO-GO**
- Fase 2 - Validacion Offline/Backtest: **NO-GO**
- Fase 3 - Paper Trading Controlado: **NO-GO**
- Fase 4 - Shadow-Live (sin dinero): **NO-GO**
- Fase 5 - Dinero Real Limitado: **NO-GO**

## Tabla Unica

| Fase | Metrica | Valor actual | Umbral | Estado |
| --- | --- | --- | --- | --- |
| Fase 1 - Calidad de Datos | Senales disponibles | 359 | >= 1000 | FAIL |
| Fase 1 - Calidad de Datos | Cobertura de datos completos | 10.31% | >= 98.50% | FAIL |
| Fase 1 - Calidad de Datos | Tasa global de nulos | 16.53% | <= 1.00% | FAIL |
| Fase 1 - Calidad de Datos | Freshness de senales (horas) | 53.71 h | <= 24.00 h | FAIL |
| Fase 2 - Validacion Offline/Backtest | Muestra de apuestas backtest | 3 | >= 500 | FAIL |
| Fase 2 - Validacion Offline/Backtest | ROI neto offline | 60.67% | >= 3.00% | OK |
| Fase 2 - Validacion Offline/Backtest | Hit rate offline | 33.33% | >= 50.00% | FAIL |
| Fase 2 - Validacion Offline/Backtest | Sharpe offline | 0.218004 | >= 0.800000 | FAIL |
| Fase 2 - Validacion Offline/Backtest | Max drawdown offline | 1.93% | <= 15.00% | OK |
| Fase 2 - Validacion Offline/Backtest | Brier score offline | 0.324042 | <= 0.220000 | FAIL |
| Fase 2 - Validacion Offline/Backtest | ECE offline | 0.549045 | <= 0.040000 | FAIL |
| Fase 3 - Paper Trading Controlado | Apuestas liquidadas paper | 13 | >= 150 | FAIL |
| Fase 3 - Paper Trading Controlado | ROI neto paper | -6.15% | >= 2.00% | FAIL |
| Fase 3 - Paper Trading Controlado | Hit rate paper | 46.15% | >= 50.00% | FAIL |
| Fase 3 - Paper Trading Controlado | CLV medio paper | pendiente | >= 0.30% | PENDIENTE |
| Fase 3 - Paper Trading Controlado | Beat close rate paper | pendiente | >= 53.00% | PENDIENTE |
| Fase 3 - Paper Trading Controlado | Max drawdown paper | 5.19% | <= 12.00% | OK |
| Fase 3 - Paper Trading Controlado | Brier score paper | 0.283418 | <= 0.210000 | FAIL |
| Fase 3 - Paper Trading Controlado | ECE paper | 0.348577 | <= 0.035000 | FAIL |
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
