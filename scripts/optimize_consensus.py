#!/usr/bin/env python
"""Optuna hyperparameter optimization for the consensus engine.

Reads cached agent predictions from `agent_predictions_log`, joins with actual
results and closing odds, then simulates consensus + Kelly betting with trial
parameters to maximize yield (ROI).

The inner loop is fully vectorized with NumPy — no Pydantic objects, no DB
queries per trial — so thousands of trials complete in seconds.

Usage::

    # Default: 500 trials, market 1
    .venv/bin/python scripts/optimize_consensus.py

    # More trials, specific market
    .venv/bin/python scripts/optimize_consensus.py --n-trials 2000 --market-id 1

    # Use Pinnacle odds instead of 1xBet
    .venv/bin/python scripts/optimize_consensus.py --bookmaker-id 4

    # Filter by league
    .venv/bin/python scripts/optimize_consensus.py --league-id 78
"""
from __future__ import annotations

import argparse
import logging
import sqlite3
import sys
from pathlib import Path

import numpy as np
import optuna

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from backend.database import DATABASE_PATH

logger = logging.getLogger(__name__)

# Default track score (ema_ev_brier) for all agents — same as consensus.py
DEFAULT_TRACK_SCORE = 0.22

# Agents we expect in the log (order matters for column layout)
AGENT_IDS = ["FormAgent", "TacticalAgent", "MarketAgent", "HistoricalAgent"]


# ---------------------------------------------------------------------------
# Data loading
# ---------------------------------------------------------------------------

def _load_dataset(
    db_path: str,
    market_id: int,
    bookmaker_id: int,
    league_id: int | None,
) -> dict:
    """Load and join predictions + results + odds into NumPy arrays.

    Returns a dict with:
        predictions: (N, 4) float — per-agent probabilities
        confidences:  (N, 4) float — per-agent confidences
        odds:         (N,)  float — decimal home odds
        outcomes:     (N,)  int   — 1 if home won, 0 otherwise
        fixture_ids:  (N,)  int   — for traceability
        n_agents:     (N,)  int   — how many agents produced predictions
    """
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row

    # Step 1: Get fixture_ids that have predictions + results + odds
    league_filter = "AND f.league_id = ?" if league_id else ""
    league_params = [league_id] if league_id else []

    sql = f"""
        SELECT DISTINCT p.fixture_id
        FROM agent_predictions_log p
        JOIN fixtures_results f ON p.fixture_id = f.fixture_id
        JOIN odds_snapshots o ON p.fixture_id = o.fixture_id
        WHERE p.market_id = ?
          AND UPPER(f.status) = 'FT'
          AND f.goals_home IS NOT NULL
          AND o.market_id = ?
          AND o.selection_key = 'home'
          AND o.bookmaker_id = ?
          {league_filter}
    """
    params = [market_id, market_id, bookmaker_id] + league_params
    fixture_ids = [r["fixture_id"] for r in conn.execute(sql, params).fetchall()]

    if not fixture_ids:
        conn.close()
        return {"n": 0}

    placeholders = ",".join("?" * len(fixture_ids))

    # Step 2: Load predictions pivoted by agent
    pred_rows = conn.execute(
        f"""
        SELECT fixture_id, agent_id, prediction, confidence
        FROM agent_predictions_log
        WHERE market_id = ? AND fixture_id IN ({placeholders})
        """,
        [market_id] + fixture_ids,
    ).fetchall()

    # Build lookup: fixture_id → {agent_id: (pred, conf)}
    pred_map: dict[int, dict[str, tuple[float, float]]] = {}
    for r in pred_rows:
        fid = r["fixture_id"]
        if fid not in pred_map:
            pred_map[fid] = {}
        pred_map[fid][r["agent_id"]] = (r["prediction"], r["confidence"])

    # Step 3: Load results
    result_rows = conn.execute(
        f"""
        SELECT fixture_id, goals_home, goals_away
        FROM fixtures_results
        WHERE fixture_id IN ({placeholders})
        """,
        fixture_ids,
    ).fetchall()
    result_map = {r["fixture_id"]: r for r in result_rows}

    # Step 4: Load home odds (take max if multiple snapshots).
    # source='api_football' prevents cross-source contamination from the
    # free_tier -> api_football cutover period, where the same semantic
    # observation can live under two source strings and MAX() would bias
    # tuning by picking whichever source happens to carry the higher odds.
    odds_rows = conn.execute(
        f"""
        SELECT fixture_id, MAX(odds) as odds
        FROM odds_snapshots
        WHERE market_id = ? AND selection_key = 'home'
          AND bookmaker_id = ? AND source = 'api_football'
          AND fixture_id IN ({placeholders})
        GROUP BY fixture_id
        """,
        [market_id, bookmaker_id] + fixture_ids,
    ).fetchall()
    odds_map = {r["fixture_id"]: r["odds"] for r in odds_rows}

    conn.close()

    # Step 5: Build aligned arrays
    valid_fids = []
    predictions = []
    confidences = []
    odds_arr = []
    outcomes = []
    n_agents_arr = []

    for fid in fixture_ids:
        if fid not in pred_map or fid not in odds_map or fid not in result_map:
            continue
        agents = pred_map[fid]
        if not agents:
            continue

        row_pred = []
        row_conf = []
        n_present = 0
        for aid in AGENT_IDS:
            if aid in agents:
                row_pred.append(agents[aid][0])
                row_conf.append(agents[aid][1])
                n_present += 1
            else:
                row_pred.append(np.nan)
                row_conf.append(np.nan)

        if n_present == 0:
            continue

        res = result_map[fid]
        home_won = 1 if res["goals_home"] > res["goals_away"] else 0

        valid_fids.append(fid)
        predictions.append(row_pred)
        confidences.append(row_conf)
        odds_arr.append(odds_map[fid])
        outcomes.append(home_won)
        n_agents_arr.append(n_present)

    n = len(valid_fids)
    if n == 0:
        return {"n": 0}

    return {
        "n": n,
        "predictions": np.array(predictions, dtype=np.float64),   # (N, 4)
        "confidences": np.array(confidences, dtype=np.float64),   # (N, 4)
        "odds": np.array(odds_arr, dtype=np.float64),             # (N,)
        "outcomes": np.array(outcomes, dtype=np.int32),            # (N,)
        "fixture_ids": np.array(valid_fids, dtype=np.int64),      # (N,)
        "n_agents": np.array(n_agents_arr, dtype=np.int32),       # (N,)
    }


# ---------------------------------------------------------------------------
# Vectorized consensus simulation
# ---------------------------------------------------------------------------

def _simulate_consensus(
    predictions: np.ndarray,   # (N, A)
    confidences: np.ndarray,   # (N, A)
    odds: np.ndarray,          # (N,)
    outcomes: np.ndarray,      # (N,)
    *,
    beta: float,
    gamma: float,
    delta: float,
    agreement_threshold: float,
    kelly_divisor: float,
    max_kelly: float = 0.05,
    track_score: float = DEFAULT_TRACK_SCORE,
    min_edge: float = 0.0,
) -> dict:
    """Simulate consensus + Kelly betting for all fixtures at once.

    Returns dict with total_profit, total_staked, n_bets, yield_pct.
    """
    N, A = predictions.shape
    mask = ~np.isnan(predictions)  # (N, A) — True where agent has a prediction

    # --- Agreement bonus per agent per fixture ---
    # For each (fixture, agent_i), count agents j where |p_i - p_j| <= threshold
    # Expand for pairwise comparison: (N, A, 1) vs (N, 1, A)
    p_i = predictions[:, :, np.newaxis]  # (N, A, 1)
    p_j = predictions[:, np.newaxis, :]  # (N, 1, A)
    m_i = mask[:, :, np.newaxis]         # (N, A, 1)
    m_j = mask[:, np.newaxis, :]         # (N, 1, A)

    # Pairwise agreement: both present, within threshold, not self
    diff = np.abs(p_i - p_j)
    # Use nan-safe comparison: set nan diffs to inf
    diff = np.where(m_i & m_j, diff, np.inf)
    agree = (diff <= agreement_threshold)
    # Exclude self-agreement
    eye = np.eye(A, dtype=bool)[np.newaxis, :, :]  # (1, A, A)
    agree = agree & ~eye

    agreeing_peers = agree.sum(axis=2)  # (N, A)
    n_present = mask.sum(axis=1, keepdims=True)  # (N, 1)
    denom = np.maximum(1, n_present - 1)  # (N, 1)
    agreement_bonus = 1.0 + delta * (agreeing_peers / denom)  # (N, A)

    # --- Weights ---
    w = track_score * (beta * np.where(mask, confidences, 0.0) + gamma * agreement_bonus)
    w = np.where(mask, w, 0.0)  # zero out missing agents
    total_w = w.sum(axis=1, keepdims=True)  # (N, 1)
    total_w = np.maximum(total_w, 1e-12)    # avoid division by zero

    # --- Weighted consensus probability ---
    consensus_prob = (w * np.where(mask, predictions, 0.0)).sum(axis=1) / total_w.squeeze()
    consensus_prob = np.clip(consensus_prob, 0.0, 1.0)

    # --- Kelly fraction ---
    b = odds - 1.0
    q = 1.0 - consensus_prob
    raw_kelly = np.where(b > 0, ((b * consensus_prob) - q) / b, 0.0)
    kelly = np.clip(raw_kelly * kelly_divisor, 0.0, max_kelly)

    # --- Edge ---
    edge = consensus_prob * odds - 1.0

    # --- Bet selection ---
    is_bet = (kelly > 0) & (edge > min_edge)

    # --- P&L ---
    profit_per_unit = np.where(outcomes == 1, odds - 1.0, -1.0)
    bet_profit = np.where(is_bet, kelly * profit_per_unit, 0.0)
    bet_staked = np.where(is_bet, kelly, 0.0)

    total_profit = bet_profit.sum()
    total_staked = bet_staked.sum()
    n_bets = is_bet.sum()

    yield_pct = (total_profit / total_staked * 100) if total_staked > 0 else 0.0

    return {
        "total_profit": float(total_profit),
        "total_staked": float(total_staked),
        "n_bets": int(n_bets),
        "yield_pct": float(yield_pct),
    }


# ---------------------------------------------------------------------------
# Optuna objective
# ---------------------------------------------------------------------------

def _make_objective(data: dict):
    """Create a closure that Optuna calls for each trial."""

    predictions = data["predictions"]
    confidences = data["confidences"]
    odds = data["odds"]
    outcomes = data["outcomes"]

    def objective(trial: optuna.Trial) -> float:
        beta = trial.suggest_float("BETA", 0.1, 1.0)
        gamma = trial.suggest_float("GAMMA", 0.1, 1.0)
        delta = trial.suggest_float("DELTA", 0.0, 1.0)
        agreement_threshold = trial.suggest_float("AGREEMENT_THRESHOLD", 0.01, 0.15)
        kelly_divisor = trial.suggest_float("KELLY_DIVISOR", 0.05, 0.50)

        result = _simulate_consensus(
            predictions,
            confidences,
            odds,
            outcomes,
            beta=beta,
            gamma=gamma,
            delta=delta,
            agreement_threshold=agreement_threshold,
            kelly_divisor=kelly_divisor,
        )

        # Penalize too few bets (likely degenerate params)
        if result["n_bets"] < max(3, len(odds) * 0.05):
            return -100.0

        return result["yield_pct"]

    return objective


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Optuna consensus optimizer")
    p.add_argument("--n-trials", type=int, default=500, help="Number of Optuna trials")
    p.add_argument("--market-id", type=int, default=1, help="Market (1=MW, 5=O/U2.5, 8=BTTS)")
    p.add_argument("--bookmaker-id", type=int, default=11, help="Bookmaker for odds (11=1xBet, 4=Pinnacle)")
    p.add_argument("--league-id", type=int, default=None, help="Filter by league_id")
    p.add_argument("--db", type=str, default=None, help="Override database path")
    p.add_argument("--seed", type=int, default=42, help="Random seed for sampler")
    return p.parse_args()


def main() -> None:
    args = _parse_args()
    logging.basicConfig(level=logging.WARNING)
    optuna.logging.set_verbosity(optuna.logging.WARNING)

    db_path = args.db or DATABASE_PATH

    print("Loading dataset...")
    data = _load_dataset(db_path, args.market_id, args.bookmaker_id, args.league_id)

    if data["n"] == 0:
        print(
            "ERROR: No fixtures found with predictions + results + odds.\n"
            "Run scripts/backfill_predictions.py first, then ensure odds exist "
            "in odds_snapshots for the target bookmaker."
        )
        sys.exit(1)

    print(
        f"Dataset: {data['n']} fixtures, "
        f"market={args.market_id}, bookmaker={args.bookmaker_id}"
    )
    home_rate = data["outcomes"].mean()
    print(f"Home win rate: {home_rate:.1%}")

    # --- Baseline with current defaults ---
    from backend.agents.consensus import (
        BETA, GAMMA, DELTA, AGREEMENT_THRESHOLD, KELLY_DIVISOR,
    )
    baseline = _simulate_consensus(
        data["predictions"],
        data["confidences"],
        data["odds"],
        data["outcomes"],
        beta=BETA,
        gamma=GAMMA,
        delta=DELTA,
        agreement_threshold=AGREEMENT_THRESHOLD,
        kelly_divisor=KELLY_DIVISOR,
    )
    print(
        f"\nBaseline (current params): "
        f"yield={baseline['yield_pct']:+.2f}%, "
        f"profit={baseline['total_profit']:+.4f}, "
        f"bets={baseline['n_bets']}/{data['n']}"
    )

    # --- Optuna study ---
    sampler = optuna.samplers.TPESampler(seed=args.seed)
    study = optuna.create_study(direction="maximize", sampler=sampler)

    print(f"\nRunning {args.n_trials} trials...")
    study.optimize(_make_objective(data), n_trials=args.n_trials, show_progress_bar=True)

    # --- Results ---
    best = study.best_trial
    print("\n" + "=" * 60)
    print("OPTIMIZATION COMPLETE")
    print("=" * 60)
    print(f"Best yield: {best.value:+.2f}%")
    print(f"Trials:     {len(study.trials)}")
    print()

    # Re-run best params for detailed stats
    best_result = _simulate_consensus(
        data["predictions"],
        data["confidences"],
        data["odds"],
        data["outcomes"],
        beta=best.params["BETA"],
        gamma=best.params["GAMMA"],
        delta=best.params["DELTA"],
        agreement_threshold=best.params["AGREEMENT_THRESHOLD"],
        kelly_divisor=best.params["KELLY_DIVISOR"],
    )
    print(
        f"Best result: yield={best_result['yield_pct']:+.2f}%, "
        f"profit={best_result['total_profit']:+.4f}, "
        f"staked={best_result['total_staked']:.4f}, "
        f"bets={best_result['n_bets']}/{data['n']}"
    )

    print("\n--- Best Params (copy to backend/agents/consensus.py) ---")
    print(f"BETA: float = {best.params['BETA']:.6f}")
    print(f"GAMMA: float = {best.params['GAMMA']:.6f}")
    print(f"DELTA: float = {best.params['DELTA']:.6f}")
    print(f"AGREEMENT_THRESHOLD: float = {best.params['AGREEMENT_THRESHOLD']:.6f}")
    print(f"KELLY_DIVISOR: float = {best.params['KELLY_DIVISOR']:.6f}")

    print(
        f"\nvs. Baseline: yield={baseline['yield_pct']:+.2f}%, "
        f"bets={baseline['n_bets']}"
    )
    delta_yield = best.value - baseline["yield_pct"]
    print(f"Improvement: {delta_yield:+.2f} pp")

    # --- Top 5 trials ---
    print("\n--- Top 5 Trials ---")
    top5 = sorted(study.trials, key=lambda t: t.value if t.value else -999, reverse=True)[:5]
    for i, t in enumerate(top5):
        print(
            f"  #{i+1}: yield={t.value:+.2f}% | "
            f"B={t.params['BETA']:.3f} G={t.params['GAMMA']:.3f} "
            f"D={t.params['DELTA']:.3f} AT={t.params['AGREEMENT_THRESHOLD']:.4f} "
            f"KD={t.params['KELLY_DIVISOR']:.3f}"
        )


if __name__ == "__main__":
    main()
