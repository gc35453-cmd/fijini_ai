# The Odds API — Feasibility Probe

- generated_at_utc: `2026-05-15T17:10:00Z`
- params: `{'sports': ['soccer_epl', 'soccer_spain_la_liga'], 'regions': 'eu', 'markets': 'h2h,totals', 'bookmakers_filter': None}`

## 1. Resumen ejecutivo

- Verdict: **THE_ODDS_API_FEASIBILITY_GO**
- Reason: 2 bookmakers útiles incluyendo Pinnacle (+ Betfair), h2h+totals 2.5 OK, timestamps por bookmaker.
- Credits usados (probe): 4 | remaining después: 496

## 2. Veredicto

**THE_ODDS_API_FEASIBILITY_GO** — 2 bookmakers útiles incluyendo Pinnacle (+ Betfair), h2h+totals 2.5 OK, timestamps por bookmaker.

## 3. Configuración (sin secretos)

```json
{
  "has_api_key": true,
  "env_var_detected": "ODDS_API_KEY",
  "env_var_candidates_checked": [
    "THE_ODDS_API_KEY",
    "ODDS_API_KEY",
    "THEODDS_API_KEY"
  ],
  "api_key_length_bucket": "present"
}
```

## 4. Soccer sports detectados

```json
{
  "sports_total": 85,
  "soccer_sports": 51,
  "soccer_keys": [
    "soccer_argentina_primera_division",
    "soccer_australia_aleague",
    "soccer_austria_bundesliga",
    "soccer_belgium_first_div",
    "soccer_brazil_campeonato",
    "soccer_brazil_serie_b",
    "soccer_chile_campeonato",
    "soccer_china_superleague",
    "soccer_conmebol_copa_libertadores",
    "soccer_conmebol_copa_sudamericana",
    "soccer_denmark_superliga",
    "soccer_efl_champ",
    "soccer_england_league1",
    "soccer_england_league2",
    "soccer_epl",
    "soccer_fa_cup",
    "soccer_fifa_world_cup",
    "soccer_fifa_world_cup_winner",
    "soccer_finland_veikkausliiga",
    "soccer_france_coupe_de_france",
    "soccer_france_ligue_one",
    "soccer_france_ligue_two",
    "soccer_germany_bundesliga",
    "soccer_germany_bundesliga2",
    "soccer_germany_bundesliga_women",
    "soccer_germany_dfb_pokal",
    "soccer_germany_liga3",
    "soccer_greece_super_league",
    "soccer_italy_serie_a",
    "soccer_italy_serie_b",
    "soccer_japan_j_league",
    "soccer_korea_kleague1",
    "soccer_league_of_ireland",
    "soccer_mexico_ligamx",
    "soccer_netherlands_eredivisie",
    "soccer_norway_eliteserien",
    "soccer_poland_ekstraklasa",
    "soccer_portugal_primeira_liga",
    "soccer_saudi_arabia_pro_league",
    "soccer_spain_la_liga",
    "soccer_spain_segunda_division",
    "soccer_spl",
    "soccer_sweden_allsvenskan",
    "soccer_sweden_superettan",
    "soccer_switzerland_superleague",
    "soccer_turkey_super_league",
    "soccer_uefa_champs_league",
    "soccer_uefa_champs_league_women",
    "soccer_uefa_europa_conference_league",
    "soccer_uefa_europa_league",
    "soccer_usa_mls"
  ],
  "expected_found": [
    "soccer_brazil_campeonato",
    "soccer_epl",
    "soccer_france_ligue_one",
    "soccer_germany_bundesliga",
    "soccer_italy_serie_a",
    "soccer_netherlands_eredivisie",
    "soccer_portugal_primeira_liga",
    "soccer_spain_la_liga"
  ],
  "expected_missing": [
    "soccer_turkey_super_lig"
  ],
  "has_epl": true,
  "has_la_liga": true,
  "has_serie_a": true,
  "has_bundesliga": true,
  "has_ligue_one": true,
  "has_eredivisie": true,
  "has_primeira_liga": true,
  "has_brazil": true,
  "has_super_lig": false
}
```

## 5. Odds sample summary

### `soccer_epl`

```json
{
  "sport": "soccer_epl",
  "events_n": 10,
  "commence_time_earliest": "2026-05-15T19:00:00Z",
  "commence_time_latest": "2026-05-19T19:15:00Z",
  "bookmakers_detected": [
    "betclic_fr",
    "betfair_ex_eu",
    "betonlineag",
    "betsson",
    "codere_it",
    "coolbet",
    "everygame",
    "gtbets",
    "leovegas_se",
    "marathonbet",
    "matchbook",
    "mybookieag",
    "nordicbet",
    "onexbet",
    "pinnacle",
    "pmu_fr",
    "sport888",
    "tipico_de",
    "unibet_fr",
    "unibet_nl",
    "unibet_se",
    "williamhill",
    "winamax_de",
    "winamax_fr"
  ],
  "bookmakers_count": 24,
  "useful_bookmakers_detected": [
    "betfair_ex_eu",
    "pinnacle"
  ],
  "useful_bookmakers_count": 2,
  "markets_detected": [
    "h2h",
    "h2h_lay",
    "totals"
  ],
  "has_h2h": true,
  "has_totals": true,
  "has_totals_2_5": true,
  "h2h_outcomes_total": 687,
  "totals_outcomes_total": 280,
  "outcomes_count_avg": 2.64,
  "bookmaker_last_update_rows": 232,
  "event_last_update_rows": 0
}
```

### `soccer_spain_la_liga`

```json
{
  "sport": "soccer_spain_la_liga",
  "events_n": 10,
  "commence_time_earliest": "2026-05-17T17:00:00Z",
  "commence_time_latest": "2026-05-17T19:15:00Z",
  "bookmakers_detected": [
    "betclic_fr",
    "betfair_ex_eu",
    "betonlineag",
    "betsson",
    "codere_it",
    "coolbet",
    "everygame",
    "leovegas_se",
    "marathonbet",
    "matchbook",
    "nordicbet",
    "onexbet",
    "pinnacle",
    "pmu_fr",
    "tipico_de",
    "unibet_fr",
    "unibet_nl",
    "unibet_se",
    "williamhill",
    "winamax_de",
    "winamax_fr"
  ],
  "bookmakers_count": 21,
  "useful_bookmakers_detected": [
    "betfair_ex_eu",
    "pinnacle"
  ],
  "useful_bookmakers_count": 2,
  "markets_detected": [
    "h2h",
    "h2h_lay",
    "totals"
  ],
  "has_h2h": true,
  "has_totals": true,
  "has_totals_2_5": true,
  "h2h_outcomes_total": 621,
  "totals_outcomes_total": 252,
  "outcomes_count_avg": 2.64,
  "bookmaker_last_update_rows": 207,
  "event_last_update_rows": 0
}
```


## 6. Bookmakers detectados (union)

- todos: `['betclic_fr', 'betfair_ex_eu', 'betonlineag', 'betsson', 'codere_it', 'coolbet', 'everygame', 'gtbets', 'leovegas_se', 'marathonbet', 'matchbook', 'mybookieag', 'nordicbet', 'onexbet', 'pinnacle', 'pmu_fr', 'sport888', 'tipico_de', 'unibet_fr', 'unibet_nl', 'unibet_se', 'williamhill', 'winamax_de', 'winamax_fr']`
- útiles: `['betfair_ex_eu', 'pinnacle']` (n=2)
- Pinnacle: **True**
- Betfair Exchange: **True**
- Bet365: **False**

## 7. Markets detectados

- supports_m1_h2h: **True**
- supports_m5_totals_2_5: **True**
- can_build_reference_fair: **True**
- can_compare_to_betfair_direct: **True**
- can_measure_clv_later: maybe — depende de timestamp/closing data; The Odds API no expone closing odds en endpoint snapshot
- has_tick_history: **False**

## 8. Timestamp / last_update quality

- timestamp_quality: **per_bookmaker_update**

## 9. Credit usage

```json
{
  "credits_used_this_probe": 4,
  "credits_remaining_after_probe": 496,
  "quota_history": [
    {
      "call": "sports",
      "x_requests_remaining": 500,
      "x_requests_used": 0,
      "x_requests_last": 0
    },
    {
      "call": "odds:soccer_epl",
      "x_requests_remaining": 498,
      "x_requests_used": 2,
      "x_requests_last": 2
    },
    {
      "call": "odds:soccer_spain_la_liga",
      "x_requests_remaining": 496,
      "x_requests_used": 4,
      "x_requests_last": 2
    }
  ]
}
```

## 10. Estimación de consumo mensual

```json
{
  "credits_per_full_scan": 4,
  "credits_per_30s_loop_per_day": 11520,
  "credits_per_5min_loop_per_day": 1152,
  "credits_per_15min_loop_per_day": 384,
  "credits_per_60min_loop_per_day": 96,
  "credits_per_60min_loop_per_month": 2880,
  "free_tier_monthly_budget": 500
}
```

## 11. Gaps vs lo que necesitamos

- No expone closing odds → CLV difícil de medir sin persistencia propia.
- No expone tick history en plan gratuito.
- No expone Betfair liquidity (back/lay sizes) por API; sólo price.
- Sólo polling REST (sin WebSocket en plan gratuito).
- Bookmaker coverage depende del plan; verificar Pinnacle/Betfair/Bet365 en plan elegido.
- Sin event_id estable cross-bookmaker explícitamente documentado.

## 12. Preguntas concretas para OpticOdds

- ¿Incluyen Pinnacle, Betfair Exchange y Bet365 para fútbol europeo y sudamericano?
- ¿Tienen streaming/WebSocket para odds updates en lugar de polling REST?
- ¿Cada update incluye timestamp por bookmaker o sólo por evento?
- ¿Tienen histórico de line movement (tick history) accesible?
- ¿Tienen closing odds (post-kickoff) para medir CLV?
- ¿Incluyen bet grading / settlement automático?
- ¿Para Betfair Exchange entregan liquidity / available_to_back+lay sizes, o sólo precio?
- ¿Cuál es la latencia promedio del feed (Pinnacle/Betfair) vs cuota real en pantalla?
- ¿Cuál es el plan mínimo para soccer-only en las 9 ligas que cubrimos (PL, La Liga, Serie A, Bundesliga, Ligue 1, Eredivisie, Primeira Liga, Brasileirão, Süper Lig)?
- ¿Pueden ofrecer trial de 7-14 días con acceso completo para validar?
- ¿Hay rate limits por minuto/segundo en streaming o REST?
- ¿Cubren M1 Match Winner y Over/Under 2.5 Goals para todas nuestras ligas?
- ¿Soportan filtro server-side por bookmaker o por liga para reducir payload?
- ¿Entregan event_id estable cross-bookmaker para hacer mapping con nuestro fixtures_results?
- ¿Cuál es la política de uso para señales detectadas en su feed (atribución, restricciones comerciales)?

## 13. Recomendación siguiente

The Odds API plan gratuito es suficiente para un MVP de Opportunity Scanner con referencia externa. NO sustituye OpticOdds para producción, pero sirve para validar pipeline antes de la reunión del miércoles 20-may. Mantener uso < 50 credits/día para no agotar plan gratuito.
