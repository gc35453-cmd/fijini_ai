# Opportunity Scanner — Feasibility Report

- generated_at_utc: `2026-05-15T02:06:24Z`
- db_path: `database/avenor.db`
- since: `2026-04-01`
- scope: `{'markets': [1, 5], 'mode': 'v1 pre-match'}`

## GO decision

**GO_IMPLEMENT_SHADOW_SCANNER** — Hay sharp ref + mapping OK pero ningún bookmaker ejecutable alcanza TIER_1. Recomendado iniciar en SHADOW para calibrar antes de SEMI_AUTO.

## Sources

| source | rows | fixtures | first | last |
|---|---:|---:|---|---|
| pinnacle_fdc_close | 107224 | 15336 | 2020-01-01T00:00:00Z | 2020-01-01T00:00:00Z |
| pinnacle_fdc | 107051 | 15316 | 2020-01-01T00:00:00Z | 2020-01-01T00:00:00Z |
| api_football | 51211 | 698 | 2026-02-14T03:46:16.366571Z | 2026-05-09T17:05:00Z |
| betfair_exchange | 22201 | 288 | 2026-04-06T18:12:58.385905Z | 2026-05-09T16:19:22Z |
| free_tier | 150 | 26 | 2026-03-06T19:21:48Z | 2026-03-07T23:26:40.693282Z |

## Bookmakers (recent window)

| source | bookmaker_id | bookmaker | rows | fixtures |
|---|---:|---|---:|---:|
| api_football | 11 | 1xBet | 34046 | 590 |
| betfair_exchange | 100 | Betfair Exchange | 22201 | 288 |
| api_football | 4 | Pinnacle | 10637 | 569 |

## Markets (recent window)

| source | market_id | market_key | fixtures |
|---|---:|---|---:|
| api_football | 1 | match_1x2 | 590 |
| api_football | 5 | ou_2_5 | 583 |
| api_football | 8 | btts | 583 |
| api_football | 45 | corners_ou | 546 |
| betfair_exchange | 1 | match_1x2 | 288 |
| api_football | 80 | cards_ou | 287 |
| betfair_exchange | 5 | ou_2_5 | 279 |
| betfair_exchange | 8 | btts | 277 |
| betfair_exchange | 31 | asian_handicap | 277 |
| betfair_exchange | 10 | double_chance | 252 |
| betfair_exchange | 45 | corners_ou | 161 |
| betfair_exchange | 80 | cards_ou | 41 |

## Sharp ref (api_football Pinnacle) × Executable overlap (M1/M5)

| executable_bookmaker | market_id | overlapping_fixtures |
|---|---:|---:|
| 1xBet (11) | 1 | 569 |
| 1xBet (11) | 5 | 569 |

## Betfair Exchange × Executable overlap (M1/M5)

| executable_bookmaker | market_id | overlapping_fixtures |
|---|---:|---:|
| Pinnacle (4) | 1 | 281 |
| 1xBet (11) | 1 | 281 |
| 1xBet (11) | 5 | 272 |
| Pinnacle (4) | 5 | 271 |

## Tier recommendation (api_football bookmakers, M1/M5)

| bookmaker | fixtures | tier | reason |
|---|---:|---|---|
| 1xBet (11) | 590 | TIER_2_SHADOW_ONLY | flagged unsafe para dinero real (feedback_1xbet_exchanges) |
| Pinnacle (4) | 569 | REFERENCE_ONLY | sharp reference, no se apuesta contra ella en v1 |

## Mapping completeness (M1/M5)

- rows total M1/M5: 15078
- missing selection_key: 0
- M5 rows con line NULL: 0
- missing bookmaker_id: 0
- mapping_confidence_pct: **100.0%**

## League coverage (recent window)

| league_id | source | fixtures |
|---:|---|---:|
| 39 | api_football | 52 |
| 39 | betfair_exchange | 32 |
| 61 | api_football | 55 |
| 61 | betfair_exchange | 36 |
| 71 | api_football | 53 |
| 71 | betfair_exchange | 29 |
| 78 | api_football | 63 |
| 78 | betfair_exchange | 29 |
| 88 | api_football | 49 |
| 88 | betfair_exchange | 36 |
| 94 | api_football | 52 |
| 94 | betfair_exchange | 35 |
| 135 | api_football | 60 |
| 135 | betfair_exchange | 46 |
| 140 | api_football | 70 |
| 140 | betfair_exchange | 45 |
| 144 | api_football | 53 |
| 179 | api_football | 31 |
| 203 | api_football | 52 |
