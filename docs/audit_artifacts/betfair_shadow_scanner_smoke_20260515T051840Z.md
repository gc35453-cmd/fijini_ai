# Betfair Shadow Scanner v0 — Smoke Report

- generated_at_utc: `2026-05-15T05:18:40Z`
- run_id: `1`
- mode: `CAPTURE_ONLY` | app_key_type: `delayed` | source: `betfair_direct`

## Verdict

**SHADOW_CAPTURE_OK** — 460 ticks across 46 markets / 23 events, no confirmable candidates (delayed key).

## Summary
```json
{
  "mode": "CAPTURE_ONLY",
  "app_key_type": "delayed",
  "source": "betfair_direct",
  "loops_completed": 4,
  "ticks_captured": 460,
  "unique_events": 23,
  "unique_markets": 46,
  "unique_runners": 115,
  "markets_by_type": {
    "MATCH_ODDS": 92,
    "OVER_UNDER_25": 92
  },
  "runners_with_back_price": 460,
  "runners_with_back_size": 460,
  "runners_with_lay_price": 460,
  "runners_with_lay_size": 460,
  "liquid_runners_n": 286,
  "liquid_markets_n": 168,
  "candidates_created": 0,
  "confirmable_candidates": 0,
  "expired_candidates": 0,
  "skipped": {},
  "loop_latency_ms_avg": 3783.2,
  "loop_latency_ms_max": 3943.3,
  "errors": [],
  "min_edge": 0.06,
  "max_edge": 0.1,
  "min_odds": 1.4,
  "max_odds": 6.0,
  "min_back_size": 100.0,
  "min_minutes_to_kickoff": 30,
  "duration_sec": 120,
  "loop_interval_sec": 30,
  "hours_ahead": 48
}
```

## Limitations

- app_key_type=delayed — Betfair entrega cuotas con retraso; NO usar para dinero real.
- is_confirmable forzado a 0 por CHECK constraint y por código.
- No se invoca placeOrders/cancelOrders/replaceOrders/updateOrders.
- Sólo escribe en tablas opportunity_* — paper_bets/shadow_bets/bankroll_ledger intactos.
- CAPTURE_ONLY: no genera candidates; sólo persiste ticks.
- SHADOW_WITH_STATIC_REFERENCE: usa última snapshot Pinnacle local, marcada stale si >24h.
- Süper Lig (203) excluida (no está en Betfair).
- Sin live betting; pre-match con kickoff >= min_minutes_to_kickoff.
