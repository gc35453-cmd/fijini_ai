# Data Backfill & Odds Limitations

Coverage, gaps, and empirical results for the Avenor.ai data layer.

## Fixtures and Statistics
Backfilled for seasons 2020-2025 across 11 leagues (25,655 fixtures total, 24,863 FT). Current FT stats coverage is 23,139 / 24,863 fixtures (93.1% overall): Ligue 1 99.9%, Brasileirão 99.8%, Primeira Liga 99.8%, Belgium 99.3%, Scotland 98.5%, Süper Lig 98.6%, Premier League 94.4%, La Liga 94.3%, Bundesliga 92.1%, Serie A 88.3%, Eredivisie 69.5% (API-Football max).

## Historical Pinnacle Odds
From football-data.co.uk: 214,275 rows for M1, M5, M31 across 10 European leagues (PL, Bundesliga, La Liga, Serie A, Eredivisie, Ligue 1, Süper Lig, Primeira Liga, Belgium, Scotland). Source: `pinnacle_fdc` (opening) and `pinnacle_fdc_close` (closing). Ingested via `scripts/ingest_historical_odds_fdc.py`. Bookmaker ID = 4 (Pinnacle). Brasileirão has no FDC coverage — odds accumulate going-forward via daily pipeline only.

## Historical Odds Gap
API-Football does NOT serve odds for already-played fixtures (`status=FT`). `fetch_historical_odds.py` only works for upcoming/scheduled matches. football-data.co.uk fills this gap for Pinnacle M1/M5/M31 only. No free source exists for historical BTTS (M8), Corners (M45), or Cards (M80) odds.

## Training vs Runtime
B3 training does NOT require odds — the model uses form/stats/H2H features only. Odds are used at runtime for edge calculation (model prob vs implied prob), not for training.

## OOS Backtest Results
As of 2026-04-12, current OOS artifacts are `b3_v9` (train 2020-2022, test 2023-2024, 10 leagues with FDC odds):
- Overall CLV +0.76% (13,483 bets), ROI -6.5%
- M1 CLV +1.11%, M5 CLV +1.17%, M31 CLV +0.03%
- Per-league CLV: Scotland (+1.15%), La Liga (+1.14%), Eredivisie (+1.12%), Primeira Liga (+1.10%), Süper Lig (+1.02%), Serie A (+0.78%), Ligue 1 (+0.70%), Belgium (+0.54%), PL (+0.22%), Bundesliga (+0.17%)
- Historical `b3_v8` references elsewhere in the repo are baseline context only; the current production/OOS documentation should be read against `b3_v9`

## Pick Filters (OOS-informed)
M31 remains excluded, Bundesliga remains excluded, and PL Kelly remains halved. Config in `scripts/papertrade_value_signals.py`: `PICK_EXCLUDED_MARKET_IDS`, `PICK_EXCLUDED_LEAGUE_IDS`, `LEAGUE_KELLY_REDUCTION`. Note: current `b3_v9` OOS has mildly positive CLV for Bundesliga (+0.17%) and M31 (+0.03%), but the live sample is still too small to justify reopening those filters. **Small bankroll filter** (in `pick_paper_bets`): when bankroll < `SMALL_BANKROLL_THRESHOLD_EUR` (50), restricts picks to M1+M5 and prioritizes inefficient leagues.

## Pick Gate Hardening (Diagnostic Fase 1)
`_fetch_pick_candidates` requires `bookmaker_ref_id != bookmaker_exec_id` (blocks self-referential baselines where model_prob was used as p_ref) and `model_source != 'heuristic_fallback'` (blocks signals without ML model). Both checks are column-aware (safe for test schemas missing these columns). `NULL league_id` is handled correctly in exclusion filters (`league_id IS NULL OR league_id NOT IN (...)`).

## Signal Columns
`prematch_value_signals` and `paper_bets` have `model_prob`, `line`, `model_source` columns (incremental migration, added Fase 1). `model_prob` stores the XGBoost probability directly; `model_source` is `calibrated_b3`, `calibrated_b2`, `baseline_bookmaker_4`, or `heuristic_fallback`. Kelly sizing in `pick_paper_bets` prefers direct `model_prob` over back-derivation from `ev_market`.

## Empirical 1xBet vs Pinnacle Spread
1,484 matched pairs: M1 +1.95% (1xBet softer), M5 -1.61% (Pinnacle better for O/U). Implication: execute M1 on 1xBet, M5 on exchanges.

## Probation Period — Belgium (144) / Scotland (179)
Activated 2026-04-10 (.env `PIPELINE_LEAGUE_IDS`). Orchestrator end-to-end verified on run #39 (`operating_day_utc=2026-04-11`, `finished_at_utc=2026-04-12`): both leagues flow through the 14 pipeline steps, Pinnacle (bookmaker_id=4) odds are available, the independent-ref gate passes, and the pipeline produces mixed `calibrated_b3` / `heuristic_fallback` signals. Current outcome: **0 picks by normal selectivity** (no Belgium/Scotland signal currently clears `DEFAULT_MIN_EDGE`=3%), not by structural blocker. Belgium/Scotland start from N=0 settled bets.

**Interpretation rule**: do not draw strong conclusions at low N. Review checkpoints at **30 days** (~2026-05-10) and **60 days** (~2026-06-10) against `check_calibration` output and `capture_clv` rolling window. Apply the same 200+ settled bets threshold already used for other markets before any structural decision.

**Kill switch (policy, not automation)**: if by the 30/60-day checkpoint CLV shows material degradation with a minimally representative sample (suggested: CLV < -3% with N ≥ 30 for the league), consider adding the league to `PICK_EXCLUDED_LEAGUE_IDS` in `scripts/papertrade_value_signals.py` — same mechanism already applied to Bundesliga (78). This is a recommendation, not an implemented automation; the decision stays manual.

**Existing infrastructure supporting this** (no new tooling required):
- `check_calibration` pipeline step (per-league drift) + `/papertrade/calibration-report` endpoint (global/by-market calibration report)
- `capture_clv` pipeline step + `EDGE_MONITOR_CLV_FLOOR` (rolling CLV guard, already auto-raises `min_edge` to 5% when breached)
- `PICK_EXCLUDED_LEAGUE_IDS` (manual kill switch)
- Optional future escalation: per-league model artifact (`b3_league_{id}`) if the generic model shows systematic miscalibration — feature flags `is_league_144/179` currently fell outside SHAP top 90%, so the model treats them via numeric `league_id` only.

## Live Paper Trading Status
Current paper history: 90 total bets, 88 settled, 2 open. Of the settled bets, 74 are executed-settled and 14 are skipped-settled; open exposure is 1 executed bet + 1 `pending_execution` bet. EUR bankroll was initialized at €18.00 (2026-03-30) and currently sits at €17.41 after 5 ledger events. Legacy bets (pre-bankroll) have `stake_eur=NULL` — no bankroll impact at settlement. This is still too little live data for definitive conclusions; the working target remains 200+ settled executed bets per market.
