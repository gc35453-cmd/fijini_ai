# Avenora.ai — Technical Walkthrough

A quantitative sports betting system that uses machine learning to detect value bets in football (soccer) markets. The system predicts match probabilities, compares them against bookmaker odds, and identifies bets where the market is mispriced.

---

## Table of Contents

1. [System Overview](#1-system-overview)
2. [The ML Model (B3 v9)](#2-the-ml-model-b3-v9)
3. [Devigging — Removing Bookmaker Margin](#3-devigging--removing-bookmaker-margin)
4. [Edge Detection — Finding Value](#4-edge-detection--finding-value)
5. [Pick Selection & Kelly Sizing](#5-pick-selection--kelly-sizing)
6. [Multi-Agent Debate System](#6-multi-agent-debate-system)
7. [Settlement & CLV Measurement](#7-settlement--clv-measurement)
8. [The Daily Pipeline](#8-the-daily-pipeline)
9. [Data Sources & Coverage](#9-data-sources--coverage)
10. [Current Results](#10-current-results)
11. [Glossary](#11-glossary)

---

## 1. System Overview

Avenora.ai is a **quantitative betting system** — the sports betting equivalent of algorithmic trading. It consists of three layers:

```
┌─────────────────────────────────────────────────────────┐
│                    AVENORA.AI SYSTEM                    │
├─────────────────────────────────────────────────────────┤
│                                                         │
│  ┌───────────┐    ┌──────────┐    ┌──────────────────┐  │
│  │   MODEL   │───>│ PIPELINE │───>│    EXECUTION     │  │
│  │           │    │          │    │                  │  │
│  │ Predicts  │    │ Detects  │    │ Tracks results,  │  │
│  │ match     │    │ edge,    │    │ measures if we   │  │
│  │ proba-    │    │ selects  │    │ actually beat    │  │
│  │ bilities  │    │ bets,    │    │ the market       │  │
│  │           │    │ sizes    │    │                  │  │
│  │           │    │ stakes   │    │                  │  │
│  └───────────┘    └──────────┘    └──────────────────┘  │
│                                                         │
│   143 features      Kelly          CLV, ROI, Brier      │
│   XGBoost           criterion      score tracking        │
│   11 leagues        devig                                │
│   7 markets         agents                               │
│                                                         │
└─────────────────────────────────────────────────────────┘
```

**Key principle**: The model predicts probabilities. The pipeline turns those probabilities into betting decisions. The execution layer measures whether those decisions actually make money.

---

## 2. The ML Model (B3 v9)

### What it is

An **XGBoost gradient-boosted tree classifier** that receives 143 numerical features about an upcoming football match and outputs the probability of each possible outcome.

It does NOT see odds, does NOT decide whether to bet, and does NOT know anything about money. It only answers: *"What is the probability of each outcome?"*

### Markets predicted

Each market has its own independently trained model:

| Market | Question | Type | Outputs |
|--------|----------|------|---------|
| **M1** (Match Winner) | Who wins? | Multiclass | home / draw / away |
| **M5** (Goals O/U 2.5) | More or fewer than 2.5 goals? | Binary | over / under |
| **M5** (Goals O/U 1.5) | More or fewer than 1.5 goals? | Binary | over / under |
| **M5** (Goals O/U 3.5) | More or fewer than 3.5 goals? | Binary | over / under |
| **M8** (BTTS) | Both teams score? | Binary | yes / no |
| **M45** (Corners O/U 9.5) | More or fewer than 9.5 corners? | Binary | over / under |
| **M80** (Cards O/U 4.5) | More or fewer than 4.5 yellow cards? | Binary | over / under |
| **M10** (Double Chance) | *Derived from M1 — no dedicated model* | — | — |
| **M31** (Asian Handicap) | *Derived from M1 — no dedicated model* | — | — |

### The 143 features

The model doesn't see team names — it sees numbers that describe the current state of both teams. These features are grouped into 14 categories:

#### a) Recent form (44 features)

For each team (home/away), across windows of **5 and 10 matches**:
- Points per game, win/draw/loss rate
- Average goals scored and conceded, goal difference
- Over 2.5 rate, BTTS rate, clean sheet rate, failure to score rate

*Example: If Bayern won 4 of their last 5 → `home_win_rate_last_5 = 0.8`*

#### b) Days since last match (2 features)

How many days since each team last played. Captures rest vs fatigue.

#### c) Fixture congestion (2 features)

How many matches each team played in the last 14 days. Captures cumulative fatigue from fixture pile-ups (cup runs, rescheduled matches).

#### d) Venue-specific form (24 features)

Same statistics as general form, but only counting matches played **at home** (for the home team) or **away** (for the away team). Window of 5.

*Captures that some teams are dominant at home but poor away.*

#### e) Streaks (6 features)

Current consecutive wins, draws, and losses for each team. Counts backwards from the most recent match until the streak breaks.

#### f) Exponential-decay goal difference (2 features)

Weighted goal difference where recent matches count much more than older ones. Half-life = 5 matches (a match from 10 games ago weighs ~25% of the most recent).

#### g) Match statistics (14 features)

Averages over the last 5 matches for each team:
- Shots on goal, total shots, possession
- Corners, yellow cards
- Expected goals (xG), pass accuracy

#### h) Corner & card specifics (10 features)

- Corners conceded (from opponent's stats)
- Corner dominance ratio (own corners / total corners)
- Cards conceded (opponent's yellow cards)
- Differentials between home and away teams

#### i) Cross-team differentials (8 features)

Direct differences (home minus away) for key metrics across both windows:
- Points per game differential
- Goal difference differential
- Over 2.5 rate differential
- BTTS rate differential

#### j) Head-to-head history (8 features)

Statistics from the last 5 direct meetings between these two teams:
- Matches played, wins by each side, draws
- Average total goals, average goals by each side
- **Confidence-scaled**: 1 meeting gets ~45% weight, 5 meetings get 100%. Prevents thin H2H data from having disproportionate influence.

#### k) League identity (9 features)

One-hot encoding of which league the match belongs to. Each of the 9 supported leagues gets a binary flag (1.0 or 0.0). Allows the model to learn league-specific patterns.

#### l) League-normalized goals (4 features)

Each team's scoring and conceding rate compared to their league's average. A team scoring 1.8 goals/game in a league that averages 1.35 gets `goals_for_vs_league_avg = +0.45`.

#### m) Referee profile (2 features)

Historical averages for the assigned referee:
- Average yellow cards per match
- Average fouls per match

#### n) ELO ratings (4 features)

League-local ELO rating system capturing long-term team strength:
- `home_elo_rating` / `away_elo_rating`: Current rating (~1500 = average)
- `diff_elo_rating`: Difference (home minus away). **#1 most important feature for M1 according to SHAP analysis.**
- `home_elo_expected_score`: Win probability based purely on ELO

How ELO works:
- Every team starts at 1500
- Winning raises your rating, losing drops it (proportional to expected outcome)
- K-factor = 20 (adjustment speed), home advantage = 60 points
- Between seasons, ratings revert 33% toward 1500 (prevents runaway inflation)
- Completely league-local — Bayern's Bundesliga ELO is independent from Champions League

```
ELO Update Formula:
  new_rating = old_rating + K * (actual_score - expected_score)

Expected Score (with home advantage):
  E = 1 / (1 + 10^((away_rating - (home_rating + 60)) / 400))
```

### How training works

The current production artifacts (`b3_v9`) train on **24,813 usable rows** built from seasons 2020-2025 across 11 leagues:

```
Historical fixtures (sorted by date)
│
├── 70% TRAIN          XGBoost learns patterns from features → outcomes
│
├── 15% CALIBRATE      Platt scaling (sigmoid) adjusts raw probabilities
│   ├── First half:    Early stopping validation (prevents overfitting)
│   └── Second half:   Post-hoc calibration fitting
│
└── 15% TEST           Evaluates log_loss and Brier score (never seen during training)
```

**Critical design decisions:**

1. **Temporal split, never random**: Data is split by date. The model trains on older data and tests on newer data. This prevents future information from leaking into training.

2. **No data leakage**: Features for fixture N are computed using ONLY fixtures 1 through N-1. League averages, referee profiles, and ELO ratings are all computed incrementally.

3. **Post-hoc calibration**: Raw XGBoost probabilities are not well-calibrated (a predicted "60%" might actually happen 55% of the time). Platt scaling via `CalibratedClassifierCV` corrects this so probabilities are trustworthy.

4. **Early stopping**: Training halts if the validation metric doesn't improve for 20 consecutive rounds, preventing overfitting.

5. **SHAP feature pruning**: After training with all 143 features, SHAP analysis identifies which features actually matter. Models are retrained with only the top 90% cumulative importance features:

| Market | Features used (of 143) |
|--------|----------------------|
| M1 (Match Winner) | 71 |
| M5 (Goals O/U) | 76 |
| M8 (BTTS) | 78 |
| M45 (Corners) | 57 |
| M80 (Cards) | 14 |

### How a real-time prediction works

When a fixture is upcoming (e.g., Bayern vs Dortmund on Saturday):

```
1. Load all finished fixtures from Bundesliga
2. Rebuild Bayern's and Dortmund's full match history
3. Compute all 143 features using ONLY past data
4. Feed the feature vector into the calibrated XGBoost model
5. Output: { home: 0.58, draw: 0.22, away: 0.20 }
```

The model's job ends here. It hands off probabilities to the pipeline.

---

## 3. Devigging — Removing Bookmaker Margin

Before comparing our model's probabilities to the market, we need to understand what the market actually thinks. Bookmaker odds include a **margin** (overround) — their profit built into every market.

### Example

A fair coin flip should be 2.00 / 2.00 (50% / 50%). But a bookmaker might offer 1.91 / 1.91:
- Implied probability: 1/1.91 = 52.4% per side
- Total: 104.7% — the extra 4.7% is the bookmaker's margin

**Devigging** removes that margin to estimate what the bookmaker's "true" probabilities are.

### Power method (primary)

Solves the equation `sum(p_i^(1/k)) = 1` using Newton-Raphson iteration, where `p_i` are the implied probabilities and `k` is found numerically.

This method corrects for **favourite-longshot bias** (FLB) — the well-documented phenomenon where bookmakers overcharge on longshots relative to favourites.

### Proportional method (fallback)

Simple normalization: each implied probability divided by the total overround. Fast but FLB-blind. Only used when the power method fails to converge.

```
Proportional:  fair_prob = implied_prob / sum(all_implied_probs)
Power:         fair_prob = implied_prob^(1/k)  where k solves sum equation
```

The system uses **Pinnacle** (bookmaker ID 4) as the reference bookmaker because Pinnacle has the sharpest odds in the market — lowest margins, most efficient pricing.

---

## 4. Edge Detection — Finding Value

This is where the model meets the market. **Edge** is the difference between what our model thinks and what the bookmaker's odds imply.

### The formula

```
edge = (model_probability * execution_odds) - 1.0
```

If the model says "home win = 58%" and the bookmaker offers 2.10 (implied 47.6%):
```
edge = (0.58 * 2.10) - 1.0 = 0.218 = +21.8%
```

This means we believe this bet has +21.8% expected value — the bookmaker is significantly underestimating the home team.

### Two bookmakers, two roles

| Role | Bookmaker | Purpose |
|------|-----------|---------|
| **Reference** | Pinnacle (ID 4) | Sharpest odds → used to compute fair probabilities via devig |
| **Execution** | 1xBet (ID 11) | Softer odds → where the bet would be placed |

The edge is calculated against the execution bookmaker's odds, but the fair baseline comes from Pinnacle's devigged odds. This two-bookmaker approach captures market inefficiency.

### Minimum thresholds

Not every positive edge is worth betting:

| Parameter | Value | Why |
|-----------|-------|-----|
| Minimum edge | 3% | Picks below 3% historically show negative ROI |
| Minimum EV | 2% | Minimum expected value to justify the bet |
| M80 (Cards) minimum edge | 5% | Cards odds are sparse/noisy, need higher threshold |
| Odds range | 1.10 - 8.00 | Extreme odds are unreliable |

---

## 5. Pick Selection & Kelly Sizing

Once edge is detected, the system decides **how much** to bet using the Kelly criterion.

### Kelly criterion

The Kelly formula determines the mathematically optimal bet size to maximize long-term bankroll growth:

```
Full Kelly = (p * b - q) / b

Where:
  p = model probability of winning
  b = decimal odds - 1 (net payout)
  q = 1 - p (probability of losing)
```

**But full Kelly is too aggressive.** A single bad run can wipe out the bankroll. The system uses **adaptive fractional Kelly** that scales with bankroll size:

| Bankroll | Kelly fraction | Max stake per bet |
|----------|---------------|-------------------|
| < €50 | 1/4 (25%) | 6% of bankroll |
| < €200 | 1/6 (~16.7%) | 4% of bankroll |
| >= €200 | 1/8 (12.5%) | 3% of bankroll |

The logic: small bankrolls need more aggressive sizing to grow, but as the bankroll increases, risk management tightens.

### Bankroll guards

Multiple safety mechanisms protect the bankroll:

- **Ruin check**: balance < €0.50 → pipeline stops picking
- **Drawdown pause**: 30% drop from peak → 24h automatic pause
- **Edge confidence monitor**: rolling 50-bet CLV < -2% → minimum edge raised to 5%
- **Small bankroll focus**: < €50 → restrict to M1+M5, prioritize inefficient leagues (Eredivisie, La Liga, Primeira Liga, Süper Lig)

### CLV guards

The system monitors historical performance and reduces stakes for underperforming segments:

- If a market has average CLV below -5% over 50+ settled bets → Kelly multiplied by 0.5
- Premier League gets 0.5x Kelly (CLV is marginal at +0.14%)
- Market 31 (Asian Handicap) excluded entirely (CLV barely positive)
- Bundesliga excluded (CLV barely positive at +0.11%)

### Execution confirmation

Picks start with `execution_status='pending_execution'`. The user must confirm or skip each bet:
- **Confirm**: optionally provide `executed_odds` if the actual odds differ from pick odds
- **Skip**: bet settles with roi=0, no bankroll impact

### Deduplication

Maximum one bet per fixture+market combination. If multiple selections qualify for the same fixture+market, only the highest EV candidate is picked.

### Pick flow diagram

```
prematch_value_signals (all computed edges)
    │
    ├── Filter: edge >= 3% (or market override)
    ├── Filter: odds in [1.10, 8.00]
    ├── Filter: exclude M31, exclude Bundesliga
    ├── Filter: not self-referential (ref != exec bookmaker)
    ├── Filter: has ML model (not heuristic fallback)
    ├── Filter: small bankroll → M1+M5 only
    │
    ├── Deduplicate: 1 bet per fixture+market (highest EV wins)
    │
    ├── Adaptive Kelly sizing (tier based on bankroll)
    ├── CLV guard: reduce Kelly 50% for negative-CLV markets
    ├── League guard: reduce Kelly 50% for PL
    ├── Cap: per-tier max stake
    │
    └── Insert into paper_bets (execution_status='pending_execution')
```

---

## 6. Multi-Agent Debate System

Beyond the core ML pipeline, a separate **multi-agent system** provides an additional layer of analysis through structured debate.

### Architecture

```
         ┌─────────────────────────────────────┐
         │          ORCHESTRATOR                │
         │   Cache check → Rounds → Store      │
         └──────────────┬──────────────────────┘
                        │
    ┌───────────────────┼───────────────────────┐
    │           ROUND 1a (parallel)             │
    │                                           │
    │  ┌──────────┐  ┌───────────┐              │
    │  │   Form   │  │ Tactical  │              │
    │  │  Agent   │  │  Agent    │              │
    │  │ (XGBoost)│  │ (xG/stats)│              │
    │  └──────────┘  └───────────┘              │
    │  ┌──────────┐  ┌───────────┐              │
    │  │  Market  │  │Historical │              │
    │  │  Agent   │  │  Agent    │              │
    │  │ (devig)  │  │  (H2H)   │              │
    │  └──────────┘  └───────────┘              │
    └───────────────────┬───────────────────────┘
                        │
              ┌─────────▼──────────┐
              │  ESCALATION GATE   │
              │  edge>10%? anomaly?│
              │  market shock?     │
              └─────────┬──────────┘
                        │ (if triggered)
              ┌─────────▼──────────┐
              │  ROUND 2: CONTEXT  │
              │  (Gemini 2.5 Flash)│
              │  Web search for    │
              │  injuries, news    │
              │  ±5% cap on adjust │
              └─────────┬──────────┘
                        │
              ┌─────────▼──────────┐
              │  CONSENSUS ENGINE  │
              │  Weighted average  │
              │  Agreement bonus   │
              │  Disagreement abort│
              │  1/4 Kelly, 5% cap│
              └────────────────────┘
```

### Round 1a — Parallel agents

Four agents analyze the fixture independently and simultaneously:

| Agent | Method | What it captures |
|-------|--------|------------------|
| **FormAgent** | B3 XGBoost model | Statistical patterns from 143 features |
| **TacticalAgent** | xG and match stats heuristics | Tactical matchup quality |
| **MarketAgent** | Odds devigging + league baselines | What the sharp market thinks |
| **HistoricalAgent** | H2H records and historical rates | Head-to-head patterns, confidence-scaled |

Each agent outputs: a **prediction** (probability 0-1), a **confidence** (0-1), and optional **anomaly flags**.

### Escalation gate

Not every match needs deep analysis. The escalation gate triggers Round 2 only when:
- Edge exceeds 10%
- An agent flags an anomaly
- A 3-sigma odds movement is detected (market shock)

### Round 2 — Context agent

When escalated, the **ContextAgent** uses Google Gemini 2.5 Flash with web search to find real-time context: injuries, suspensions, weather, managerial changes. It returns a probability adjustment, **hard-capped at ±5%** to prevent the LLM from overpowering the quantitative agents.

### Consensus engine

The final decision combines all agent predictions using weighted averaging:

```
Weight = track_score * (0.6 * confidence + 0.4 * agreement_bonus)

Where:
  track_score = agent's historical EV-Brier accuracy
  confidence = agent's self-reported confidence
  agreement_bonus = 1 + 0.3 * (agreeing_peers / (n - 1))
  (an agent "agrees" if predictions are within 5% of each other)
```

**Abort conditions** (no bet placed):
- All agent weights below threshold (epsilon < 1e-12)
- Qualified agents disagree by more than 25% spread → too uncertain

---

## 7. Settlement & CLV Measurement

### Settlement

When a match finishes (status = FT), the system resolves each paper bet:
- **Win**: profit = stake * (odds - 1)
- **Loss**: profit = -stake
- **Push** (Asian Handicap): stake returned

Settlement is idempotent: `WHERE id = ? AND result IS NULL` prevents double-settlement.

### CLV — Closing Line Value

CLV is the **gold standard metric** for evaluating a betting system. It measures whether you consistently get better odds than the closing line (the final odds before kickoff).

```
CLV = ln(closing_odds / pick_odds)
```

- **Positive CLV**: You got better odds than the market's final price → you beat the close
- **Negative CLV**: The market moved against you → you got worse odds

**Why CLV matters more than ROI:**

ROI (actual profit/loss) is extremely noisy in sports betting. You can make perfect picks and still lose money over thousands of bets due to variance. CLV is more stable because it measures the *quality of your odds* rather than the *outcome of random events*.

The theory: if you consistently beat the closing line, you **will** be profitable in the long run, because the closing line is approximately efficient.

**Example:**
```
Pick "Real Madrid wins" at odds 2.10
Market closes at 2.05

CLV = ln(2.10 / 2.05) = +0.024 = +2.4%
→ We got 2.4% better odds than the final market price
```

### The CLV-ROI gap

In practice, CLV and ROI can diverge significantly, especially with small margins:

| Metric | Our result |
|--------|-----------|
| CLV | +0.76% (beating the close) |
| ROI | -6.5% (losing money) |

This gap can exist because:
1. +0.76% is a very thin edge — variance can overwhelm it even over 13K bets
2. CLV is measured against Pinnacle close, which still has a small margin
3. Convergence of ROI to CLV may require 50K+ bets at this edge level

---

## 8. The Daily Pipeline

The system runs a **14-step automated pipeline** that orchestrates the entire flow from data ingestion to performance measurement.

```
┌──────────────────────────────────────────────────────────────┐
│                      DAILY PIPELINE                          │
├──────────────────────────────────────────────────────────────┤
│                                                              │
│  DATA INGESTION                                              │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐       │
│  │ 1. Ingest    │  │ 2. Sync      │  │ 3. Sync odds │       │
│  │ fixtures &   │──│ partidos     │──│ snapshots    │       │
│  │ results      │  │ table        │  │ (bookmakers) │       │
│  └──────────────┘  └──────────────┘  └──────┬───────┘       │
│                                             │               │
│  ┌──────────────┐                           │               │
│  │ 4. Prefetch  │◄──────────────────────────┘               │
│  │ upcoming odds│                                           │
│  └──────┬───────┘                                           │
│         │                                                   │
│  ┌──────▼───────┐                                           │
│  │ 5. Capture   │  Betfair odds (non-fatal warning path)    │
│  │ Betfair odds │                                           │
│  └──────┬───────┘                                           │
│         │                                                   │
│  SIGNAL GENERATION                                          │
│  ┌──────▼───────┐                                           │
│  │ 6. Compute   │  Model + Devig + Edge calculation         │
│  │ value signals│  → prematch_value_signals table           │
│  └──────┬───────┘                                           │
│         │                                                   │
│  BET SELECTION                                              │
│  ┌──────▼───────┐                                           │
│  │ 7. Pick      │  Kelly sizing + guards + filters          │
│  │ paper bets   │  → paper_bets table                       │
│  └──────┬───────┘                                           │
│         │                                                   │
│  RESULTS & SETTLEMENT                                       │
│  ┌──────▼───────┐  ┌──────────────┐  ┌──────────────┐       │
│  │ 8-9. Sync   │──│ 10. Ingest   │──│ 11. Settle   │       │
│  │ results     │  │ statistics   │  │ paper bets   │       │
│  │ (dry + real)│  │ (xG, corners)│  │ (win/loss)   │       │
│  └──────────────┘  └──────────────┘  └──────┬───────┘       │
│                                             │               │
│  MEASUREMENT                                                │
│  ┌──────────────┐  ┌──────────────┐         │               │
│  │ 12. Capture  │◄─┘  13. Check   │         │               │
│  │ CLV (closing │──│ calibration  │         │               │
│  │ line value)  │  │ (Brier, ECE) │         │               │
│  └──────────────┘  └──────┬───────┘         │               │
│                           │                 │               │
│  ┌──────────────┐         │                 │               │
│  │ 14. Cleanup  │◄────────┘                 │               │
│  └──────────────┘                                           │
│                                                              │
└──────────────────────────────────────────────────────────────┘
```

Each step is tracked with status (success/skipped/failed), timing, and logs. The pipeline is orchestrated by `daily_pipeline.py` (API-driven) or `pipeline_runs_service.py` (scheduled via APScheduler).

---

## 9. Data Sources & Coverage

### Fixture & statistics data

| Source | Data | Coverage |
|--------|------|----------|
| API-Football (v3) | Fixtures, results, odds, statistics | 11 leagues, seasons 2020-2025 (25,655 fixtures in DB) |
| football-data.co.uk | Historical Pinnacle odds (M1, M5, M31) | 10 European leagues (214,275 odds rows) |

### Leagues supported

| League | ID | Stats coverage | Historical odds |
|--------|----|---------------|----------------|
| Bundesliga | 78 | ~92% | Yes |
| Premier League | 39 | ~95% | Yes |
| La Liga | 140 | ~95% | Yes |
| Serie A | 135 | ~88% | Yes |
| Eredivisie | 88 | ~70% | Yes |
| Ligue 1 | 61 | ~100% | Yes |
| Brasileirao | 71 | ~100% | No (going-forward only) |
| Super Lig | 203 | ~100% | Yes |
| Primeira Liga | 94 | ~100% | Yes |
| Jupiler Pro League | 144 | ~99% | Yes |
| Premiership (SCO) | 179 | ~99% | Yes |

### Key limitation

API-Football does **not** serve odds for already-played fixtures. Historical Pinnacle odds come from football-data.co.uk, which only covers M1, M5, and M31. There is no free source for historical BTTS (M8), Corners (M45), or Cards (M80) odds — those markets can only be evaluated going-forward as the daily pipeline accumulates data.

---

## 10. Current Results

### Out-of-sample backtest (b3_v9)

**Setup**: Train on 2020-2022, test on 2023-2024, 10 leagues with Pinnacle historical odds (`ml_model/artifacts/b3_oos_v9`).

| Metric | Value |
|--------|-------|
| Total bets | 13,483 |
| Overall CLV | **+0.76%** |
| Overall ROI | -6.5% |

**Per market:**

| Market | Bets | CLV |
|--------|------|-----|
| M1 (Match Winner) | 4,804 | **+1.11%** |
| M5 (Goals O/U) | 4,122 | **+1.17%** |
| M31 (Asian HC) | 4,557 | +0.03% |

**Per league CLV (best to worst):**

| League | CLV |
|--------|-----|
| Premiership (SCO) | +1.15% |
| La Liga | +1.14% |
| Eredivisie | +1.12% |
| Primeira Liga | +1.10% |
| Super Lig | +1.02% |
| Serie A | +0.78% |
| Ligue 1 | +0.70% |
| Jupiler Pro League | +0.54% |
| Premier League | +0.22% |
| Bundesliga | +0.17% |

**Key insight**: Mid-tier leagues still carry the healthiest edge, but the refreshed `b3_v9` mix is no longer "small leagues only" — Scotland entered near the top immediately, Belgium is positive, and PL/Bundesliga remain the thinnest edges.

### Historical validation (v7 → v8 ELO jump)

ELO ratings (introduced in v8 and retained in current v9) improved CLV from +0.67% to +0.74% in the earlier v7 → v8 transition:
- Portfolio-level permutation test: p=0.089 (suggestive but not significant at alpha=0.05)
- Marginal bets test: p=0.0007 (highly significant) — v8 adds bets with +1.29% CLV while dropping bets with only +0.63% CLV

---

## 11. Glossary

| Term | Definition |
|------|-----------|
| **CLV** | Closing Line Value — `ln(closing_odds / pick_odds)`. Measures whether you got better odds than the market's final price. |
| **Edge** | `(model_prob * odds) - 1`. Expected profit per unit staked. |
| **EV** | Expected Value — the average profit you'd make if you placed this bet infinite times. |
| **Devig** | Removing the bookmaker's margin from odds to estimate fair probabilities. |
| **Kelly criterion** | Formula that determines optimal bet size based on edge and probability. |
| **Fractional Kelly** | Using a fraction (1/8 or 1/4) of full Kelly to reduce volatility. |
| **SHAP** | SHapley Additive exPlanations — method to measure feature importance in ML models. |
| **ELO** | Rating system (originally from chess) that tracks team strength over time. |
| **Brier score** | Calibration metric — measures how well predicted probabilities match actual outcomes (lower = better). |
| **FLB** | Favourite-Longshot Bias — bookmakers systematically overcharge on longshots. |
| **Overround** | The total implied probability exceeding 100% — the bookmaker's built-in margin. |
| **XGBoost** | Extreme Gradient Boosting — the ML algorithm used for all models. |
| **OOS** | Out-of-sample — evaluation on data the model never saw during training. |
| **ROI** | Return on Investment — `(profit / total_staked) * 100`. |
| **Pinnacle** | Sharp bookmaker with lowest margins, used as the reference for fair odds. |
| **Paper bet** | Simulated bet (not real money) used to track system performance. |
| **Calibration** | How well predicted probabilities correspond to actual frequencies. A model that says "60%" should be right ~60% of the time. |
