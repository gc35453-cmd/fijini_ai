# Opportunity Scanner — Offline Replay

- generated_at_utc: `2026-05-15T03:51:24Z`
- db_path: `database/avenor.db`
- params: `{'start_date': '2026-04-01', 'end_date': None, 'min_edge': 0.04, 'min_odds': 1.4, 'max_odds': 8.0, 'reference_primary': ['api_football', 4], 'reference_secondary': ['betfair_exchange', 100], 'm5_line_scope': 2.5}`

## 1. Executive summary

- Decision: **OFFLINE_REPLAY_PROMISING** — 1 segmentos con sample >=50, ROI>0 y edge>min. Global ROI +0.3016 en 63 settled bets.
- Recommended next step: Reactivar feed odds (API-Football u otro proveedor) e implementar scanner real-time en SHADOW para validar duración/slippage en los segmentos PROMISING.
- Opportunities detected: 74 | settled: 63 | wins: 25 | win_rate: 0.3968
- ROI flat 1u: **+0.3016** | total PnL 1u: +19.0000
- avg_edge: 0.0748 | median_edge: 0.0608 | avg_offered_odds: 3.7432
- max_drawdown_unit: 5.0000 | longest_losing_streak: 5
- CLV available: 0 (0.0% of settled) | avg_clv: None | beat_close_rate: None

## 2. Data sources and limitations

- API-Football subscription/API key NO está activa actualmente — no hay scanner real-time disponible.
- odds_snapshots es upsert: 1 fila por (fixture,market,selection,line,bookmaker,source). No hay tick-by-tick.
- No se puede validar duración real de una oportunidad ni cuánto persistió el edge.
- No se puede medir slippage real entre detected_odds y executed_odds.
- No se puede validar confirmability manual ni latencia humana.
- No se conocen los límites de stake/restricciones por bookmaker.
- 1xBet está marcado SHADOW_ONLY (feedback_1xbet_exchanges); no es candidato para dinero real.
- Liquidez Betfair Exchange no se valida — el feed actual no expone volumen disponible por selección.
- Closing odds: pinnacle_fdc_close es histórico (2020), no cruza con fixtures recientes. api_football is_closing=1 sólo cubre puñado de fixtures recientes ⇒ CLV mayormente UNAVAILABLE.
- Reference Pinnacle vía api_football puede no reflejar el momento de máxima eficiencia; el verdadero close sharp no está capturado.

### Skip counts

- `SIM_SKIPPED_EDGE_BELOW_THRESHOLD`: 3900
- `SIM_SKIPPED_ODDS_OUT_OF_RANGE`: 244
- `SIM_SKIPPED_INCOMPLETE_REFERENCE`: 54

## 3. Reference/executable coverage

- Reference primary: `['api_football', 4]` (Pinnacle via api_football, devig power)
- Reference secondary: `['betfair_exchange', 100]` (Betfair Exchange, not used as primary)

## 4. Global metrics

```json
{
  "opportunities_n": 74,
  "settled_n": 63,
  "wins_n": 25,
  "no_result_n": 11,
  "win_rate": 0.3968,
  "roi_flat_1u": 0.3016,
  "total_pnl_flat_1u": 19.0,
  "avg_edge": 0.0748,
  "median_edge": 0.0608,
  "avg_offered_odds": 3.7432,
  "avg_fair_odds": 3.4828,
  "clv_available_n": 0,
  "clv_available_rate": 0.0,
  "avg_clv": null,
  "beat_close_rate": null,
  "max_drawdown_unit": 5.0,
  "longest_losing_streak": 5
}
```

## 5. By executable bookmaker/source

| key | n | settled | wins | win_rate | ROI 1u | total PnL | avg_edge | avg_odds | clv_n | beat_close | max_dd | streak |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Betfair Exchange [betfair_exchange] | 58 | 50 | 22 | 0.440 | +0.4532 | +22.6600 | 0.0778 | 3.870 | 0 | None | 6.760 | 6 |
| 1xBet [api_football] | 16 | 13 | 3 | 0.231 | -0.2815 | -3.6600 | 0.0641 | 3.284 | 0 | None | 8.000 | 8 |

## 6. By market

| key | n | settled | wins | win_rate | ROI 1u | total PnL | avg_edge | avg_odds | clv_n | beat_close | max_dd | streak |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| M1_match_1x2 | 52 | 45 | 13 | 0.289 | +0.2304 | +10.3700 | 0.0807 | 4.345 | 0 | None | 8.360 | 8 |
| M5_ou_2_5 | 22 | 18 | 12 | 0.667 | +0.4794 | +8.6300 | 0.0609 | 2.322 | 0 | None | 1.570 | 1 |

## 6b. By league

| key | n | settled | wins | win_rate | ROI 1u | total PnL | avg_edge | avg_odds | clv_n | beat_close | max_dd | streak |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| league_94 | 13 | 13 | 6 | 0.462 | +0.7369 | +9.5800 | 0.0930 | 3.804 | 0 | None | 4.000 | 4 |
| league_140 | 17 | 12 | 5 | 0.417 | +0.1800 | +2.1600 | 0.0756 | 3.558 | 0 | None | 3.000 | 3 |
| league_61 | 11 | 10 | 3 | 0.300 | -0.3820 | -3.8200 | 0.0660 | 2.927 | 0 | None | 6.070 | 5 |
| league_78 | 8 | 7 | 2 | 0.286 | -0.3243 | -2.2700 | 0.0570 | 3.411 | 0 | None | 3.000 | 3 |
| league_135 | 9 | 6 | 2 | 0.333 | +1.2000 | +7.2000 | 0.0660 | 5.397 | 0 | None | 3.000 | 3 |
| league_71 | 5 | 5 | 4 | 0.800 | +1.8380 | +9.1900 | 0.0739 | 3.918 | 0 | None | 1.000 | 1 |
| league_39 | 5 | 4 | 2 | 0.500 | -0.0900 | -0.3600 | 0.0524 | 3.288 | 0 | None | 1.000 | 1 |
| league_88 | 4 | 4 | 0 | 0.000 | -1.0000 | -4.0000 | 0.1154 | 3.755 | 0 | None | 4.000 | 4 |
| league_203 | 2 | 2 | 1 | 0.500 | +0.6600 | +1.3200 | 0.0862 | 3.975 | 0 | None | 1.000 | 1 |

## 6c. By market × league

| key | n | settled | wins | win_rate | ROI 1u | total PnL | avg_edge | avg_odds | clv_n | beat_close | max_dd | streak |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| M1|L94 | 10 | 10 | 4 | 0.400 | +0.7780 | +7.7800 | 0.1002 | 4.255 | 0 | None | 4.000 | 4 |
| M1|L140 | 10 | 7 | 2 | 0.286 | -0.1514 | -1.0600 | 0.0825 | 4.300 | 0 | None | 2.000 | 2 |
| M1|L135 | 9 | 6 | 2 | 0.333 | +1.2000 | +7.2000 | 0.0660 | 5.397 | 0 | None | 3.000 | 3 |
| M1|L61 | 7 | 6 | 1 | 0.167 | -0.6783 | -4.0700 | 0.0636 | 3.124 | 0 | None | 4.070 | 4 |
| M1|L78 | 5 | 5 | 1 | 0.200 | -0.3400 | -1.7000 | 0.0617 | 4.292 | 0 | None | 2.000 | 2 |
| M5|L140 | 7 | 5 | 3 | 0.600 | +0.6440 | +3.2200 | 0.0658 | 2.499 | 0 | None | 2.000 | 2 |
| M1|L88 | 4 | 4 | 0 | 0.000 | -1.0000 | -4.0000 | 0.1154 | 3.755 | 0 | None | 4.000 | 4 |
| M5|L61 | 4 | 4 | 2 | 0.500 | +0.0625 | +0.2500 | 0.0701 | 2.583 | 0 | None | 2.000 | 2 |
| M1|L71 | 3 | 3 | 2 | 0.667 | +2.3000 | +6.9000 | 0.0910 | 5.100 | 0 | None | 1.000 | 1 |
| M5|L94 | 3 | 3 | 2 | 0.667 | +0.6000 | +1.8000 | 0.0690 | 2.300 | 0 | None | 1.000 | 1 |
| M1|L203 | 2 | 2 | 1 | 0.500 | +0.6600 | +1.3200 | 0.0862 | 3.975 | 0 | None | 1.000 | 1 |
| M1|L39 | 2 | 2 | 0 | 0.000 | -1.0000 | -2.0000 | 0.0566 | 5.100 | 0 | None | 2.000 | 2 |
| M5|L39 | 3 | 2 | 2 | 1.000 | +0.8200 | +1.6400 | 0.0496 | 2.080 | 0 | None | 0.000 | 0 |
| M5|L71 | 2 | 2 | 2 | 1.000 | +1.1450 | +2.2900 | 0.0482 | 2.145 | 0 | None | 0.000 | 0 |
| M5|L78 | 3 | 2 | 1 | 0.500 | -0.2850 | -0.5700 | 0.0492 | 1.943 | 0 | None | 1.000 | 1 |

## 7. By edge bucket

| key | n | settled | wins | win_rate | ROI 1u | total PnL | avg_edge | avg_odds | clv_n | beat_close | max_dd | streak |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 04_06 | 35 | 29 | 11 | 0.379 | +0.1366 | +3.9600 | 0.0493 | 3.260 | 0 | None | 4.680 | 4 |
| 06_10 | 27 | 24 | 12 | 0.500 | +0.8558 | +20.5400 | 0.0751 | 4.231 | 0 | None | 3.000 | 3 |
| 10_20 | 9 | 8 | 2 | 0.250 | -0.4375 | -3.5000 | 0.1199 | 4.244 | 0 | None | 4.000 | 4 |
| 20_plus | 3 | 2 | 0 | 0.000 | -1.0000 | -2.0000 | 0.2343 | 3.483 | 0 | None | 2.000 | 2 |

## 7b. By odds bucket

| key | n | settled | wins | win_rate | ROI 1u | total PnL | avg_edge | avg_odds | clv_n | beat_close | max_dd | streak |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 4.00_8.00 | 26 | 23 | 6 | 0.261 | +0.6000 | +13.8000 | 0.0810 | 5.920 | 0 | None | 8.000 | 8 |
| 1.80_2.50 | 25 | 21 | 13 | 0.619 | +0.3033 | +6.3700 | 0.0676 | 2.129 | 0 | None | 3.000 | 3 |
| 2.50_4.00 | 21 | 18 | 5 | 0.278 | -0.0889 | -1.6000 | 0.0777 | 3.173 | 0 | None | 5.320 | 4 |
| 1.40_1.80 | 2 | 1 | 1 | 1.000 | +0.4300 | +0.4300 | 0.0548 | 1.605 | 0 | None | 0.000 | 0 |

## 8. Candidate segments

- PROMISING: 1 | WEAK: 1 | NO_SIGNAL: 26

### Promising

| scope | key | settled | ROI 1u | avg_edge | avg_clv |
|---|---|---:|---:|---:|---:|
| bookmaker | Betfair Exchange [betfair_exchange] | 50 | +0.4532 | 0.0778 | None |

### Weak

| scope | key | settled | ROI 1u | avg_edge | avg_clv |
|---|---|---:|---:|---:|---:|
| market | M1_match_1x2 | 45 | +0.2304 | 0.0807 | None |

## 9. CLV availability

- Settled bets with closing odds: 0/63 (0.0%)
- avg_clv: None | beat_close_rate: None
- Closing sources used: pinnacle_fdc_close (histórico) + api_football is_closing=1 (escaso para fixtures recientes).

## 10. Risk / drawdown

- max_drawdown_unit (1u flat, ordered by kickoff): 5.0
- longest_losing_streak: 5

## 11. Decision

**OFFLINE_REPLAY_PROMISING** — 1 segmentos con sample >=50, ROI>0 y edge>min. Global ROI +0.3016 en 63 settled bets.

## 12. Recommended next step

Reactivar feed odds (API-Football u otro proveedor) e implementar scanner real-time en SHADOW para validar duración/slippage en los segmentos PROMISING.
