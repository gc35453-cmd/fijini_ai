# Opportunity Scanner — Betfair Robustness Audit

- generated_at_utc: `2026-05-15T04:24:16Z`
- db_path: `database/avenor.db`
- params: `{'start_date': '2026-04-01', 'end_date': None, 'min_edge': 0.04, 'min_odds': 1.4, 'max_odds': 8.0, 'executable': {'source': 'betfair_exchange', 'bookmaker_id': 100}, 'reference': {'source': 'api_football', 'bookmaker_id': 4}, 'bootstrap_iterations': 5000, 'bootstrap_seed': 20260515}`

## 1. Resumen ejecutivo

- Betfair offline (baseline): n=58, settled=50, win_rate=0.4400, ROI gross=+0.4532
- ROI con 5% comisión: **+0.4025** (total +20.1270 u)
- Bootstrap (5%): mean=+0.4040 | CI95=[-0.1148, +0.9829] | P(ROI>0|5%)=0.9272
- Concentración (5%): top5_share=1.3074, ROI excl top5 wins=-0.1375

## 2. Veredicto

- primary: **BETFAIR_WEAK_PROMISING**
- secondary: **NEEDS_REALTIME_SHADOW**
- reason: settled=50, ROI@5%=+0.4025 pero CI95_low=-0.1148, P(ROI>0|5%)=0.93, ROI_excl_top5=-0.1375, loo_market_negative=False — señal no robusta.

## 3. Baseline Betfair offline

```json
{
  "opportunities_n": 58,
  "settled_n": 50,
  "wins_n": 22,
  "win_rate": 0.44,
  "roi_gross": 0.4532,
  "roi_after_commission": 0.4532,
  "total_pnl_after_commission": 22.66,
  "avg_edge": 0.0778,
  "avg_offered_odds": 3.8698,
  "max_drawdown_unit": 6.76,
  "longest_losing_streak": 6
}
```

## 4. ROI con comisión

| commission | settled | win_rate | ROI gross | ROI after comm | total PnL | max DD | streak |
|---|---:|---:|---:|---:|---:|---:|---:|
| 0% | 50 | 0.4400 | +0.4532 | +0.4532 | +22.6600 | 6.7600 | 6 |
| 2% | 50 | 0.4400 | +0.4532 | +0.4329 | +21.6468 | 6.8452 | 6 |
| 5% | 50 | 0.4400 | +0.4532 | +0.4025 | +20.1270 | 7.0030 | 6 |
| 6.5% | 50 | 0.4400 | +0.4532 | +0.3873 | +19.3671 | 7.0819 | 6 |

## 5. Threshold sweep (5% commission)

| min_edge | n | settled | win_rate | ROI gross | ROI after 5% | max DD | streak |
|---|---:|---:|---:|---:|---:|---:|---:|
| 0.04 | 58 | 50 | 0.4400 | +0.4532 | +0.4025 | 7.0030 | 6 |
| 0.06 | 31 | 27 | 0.4444 | +0.6067 | +0.5486 | 4.0000 | 4 |
| 0.08 | 16 | 14 | 0.3571 | +0.1507 | +0.1110 | 4.9765 | 4 |
| 0.1 | 12 | 10 | 0.2000 | -0.5500 | -0.5625 | 5.8600 | 5 |

## 6. Odds buckets (gross)

| bucket | n | settled | ROI gross | ROI 5% |
|---|---:|---:|---:|---:|
| 1.40_2.00 | 8 | 7 | +0.5400 | +0.5059 |
| 2.00_2.50 | 14 | 12 | +0.3067 | +0.2705 |
| 2.50_4.00 | 12 | 10 | -0.0600 | -0.0920 |
| 4.00_8.00 | 24 | 21 | +0.7524 | +0.6790 |

## 6b. Max odds caps (5%)

| max_odds | n | settled | win_rate | ROI gross | ROI after 5% | max DD | streak |
|---|---:|---:|---:|---:|---:|---:|---:|
| 4.0 | 35 | 30 | 0.5333 | +0.1953 | +0.1622 | 4.0000 | 4 |
| 6.0 | 47 | 40 | 0.4750 | +0.2515 | +0.2127 | 5.0030 | 4 |
| 8.0 | 58 | 50 | 0.4400 | +0.4532 | +0.4025 | 7.0030 | 6 |

## 7. Edge buckets

| bucket | range | n | settled | win_rate | ROI gross | ROI 5% |
|---|---|---:|---:|---:|---:|---:|
| 04_06 | [0.04, 0.06] | 27 | 23 | 0.4348 | +0.2730 | +0.2311 |
| 06_10 | [0.06, 0.1] | 19 | 17 | 0.5882 | +1.2871 | +1.2021 |
| 10_20 | [0.1, 0.2] | 9 | 8 | 0.2500 | -0.4375 | -0.4531 |
| 20_plus | [0.2, inf] | 3 | 2 | 0.0000 | -1.0000 | -1.0000 |

## 8. Concentration (5% commission)

```json
{
  "settled_n": 50,
  "total_pnl": 20.127,
  "roi": 0.4025,
  "top5_pnl": 26.315,
  "top5_share_of_total_pnl": 1.3074,
  "top10_pnl": 36.746,
  "top10_share_of_total_pnl": 1.8257,
  "roi_excluding_top5_wins": -0.1375,
  "roi_excluding_top10_wins": -0.4155,
  "biggest_win_pnl": 6.27,
  "biggest_loss_pnl": -1.0,
  "biggest_win_share_of_total_pnl": 0.3115
}
```

## 9. Bootstrap

### 5% commission

```json
{
  "iterations": 5000,
  "n": 50,
  "commission": 0.05,
  "roi_mean": 0.404,
  "ci95_low": -0.1148,
  "ci95_high": 0.9829,
  "ci99_low": -0.2955,
  "ci99_high": 1.1835,
  "p_roi_positive_gross": 0.9454,
  "p_roi_positive_after_5pct_commission": 0.9272
}
```

### Gross (0%)

```json
{
  "iterations": 5000,
  "n": 50,
  "commission": 0.0,
  "roi_mean": 0.4547,
  "ci95_low": -0.0858,
  "ci95_high": 1.06,
  "ci99_low": -0.2742,
  "ci99_high": 1.27,
  "p_roi_positive_gross": 0.9454,
  "p_roi_positive_after_5pct_commission": 0.9272
}
```

## 10. Leave-one-out by league (5%)

| excluded | n | settled | ROI 5% | max DD |
|---|---:|---:|---:|---:|
| 135 | 51 | 46 | +0.2497 | 6.0310 |
| 140 | 46 | 41 | +0.4317 | 6.9720 |
| 39 | 53 | 46 | +0.4472 | 6.0030 |
| 61 | 50 | 42 | +0.5263 | 6.8865 |
| 71 | 53 | 45 | +0.2544 | 11.0075 |
| 78 | 52 | 45 | +0.4563 | 5.0030 |
| 88 | 55 | 47 | +0.4921 | 6.9720 |
| 94 | 46 | 38 | +0.3664 | 5.0310 |

## 10b. Leave-one-out by market (5%)

| excluded | n | settled | ROI 5% | max DD |
|---|---:|---:|---:|---:|
| 1 | 22 | 18 | +0.4388 | 1.5915 |
| 5 | 36 | 32 | +0.3821 | 8.7415 |

## 10c. Leave-one-out by odds bucket (5%)

| excluded | n | settled | ROI 5% | max DD |
|---|---:|---:|---:|---:|
| 1.40_1.80 | 56 | 49 | +0.4024 | 7.0030 |
| 1.80_2.50 | 38 | 32 | +0.4296 | 11.0000 |
| 2.50_4.00 | 46 | 40 | +0.5262 | 6.0000 |
| 4.00_8.00 | 34 | 29 | +0.2023 | 3.0000 |

## 10d. Leave-one-out by edge bucket (5%)

| excluded | n | settled | ROI 5% | max DD |
|---|---:|---:|---:|---:|
| 04_06 | 31 | 27 | +0.5486 | 4.0000 |
| 06_10 | 39 | 33 | -0.0094 | 11.3520 |
| 10_20 | 49 | 42 | +0.5655 | 6.1430 |
| 20_plus | 55 | 48 | +0.4610 | 6.0000 |

## 11. Mapping sanity

```json
{
  "self_comparison_count": 0,
  "wrong_market_key_count": 0,
  "wrong_m5_line_count": 0,
  "unsafe_bookmaker_as_real_money_candidate": 0,
  "invented_clv_rows": 0,
  "all_executable_is_betfair": true
}
```

## 12. Settlement sanity

```json
{
  "n": 58,
  "result_status_mismatches": 0
}
```

## 13. Limitaciones críticas

- API-Football no está activa — sin scanner real-time disponible.
- odds_snapshots es upsert — no se puede medir duración real ni decay del edge.
- CLV 0% disponible para la ventana — no se prueba que la cuota offered sea pre-close real.
- Liquidez Betfair no validada — el feed actual no expone volumen disponible por selección.
- Sample chico (50–63 settled bets) — intervalos amplios incluso con bootstrap.
- 1xBet sigue SHADOW_ONLY (feedback_1xbet_exchanges) — no se considera real-money candidate.
- Comisión Betfair en cuenta real puede variar 2–7% según rebate y país; se simulan 0/2/5/6.5%.
- Slippage real (cuota disponible al ejecutar) no se modela.

## 14. Recomendación

NO subir a SEMI_AUTO. Implementar scanner real-time en SHADOW para validar la señal con CLV real, duración y liquidez. Requisitos antes de plantear SEMI_AUTO: (a) ≥200 settled bets, (b) ROI after 5% > 0 con CI95 lower > 0, (c) CLV mean > 0 sobre la nueva muestra, (d) ROI sobrevive a leave-one-market-out y leave-one-league-out, (e) ROI sin top-5 wins > 0, (f) liquidez Betfair verificada por feed.
