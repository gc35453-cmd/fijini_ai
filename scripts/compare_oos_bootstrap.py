#!/usr/bin/env python3
"""Bootstrap + permutation test comparing b3_v7 vs b3_v8 OOS backtests.

CLV for a given (fixture, market, selection) is identical across models because
CLV = ln(closing_odds / opening_odds). The model only changes WHICH bets are
selected and HOW MUCH is staked. The correct comparison is portfolio-level:
  - Do the bets v8 added have better CLV than the bets v7 had?
  - Is the overall portfolio CLV improvement real or noise?

Usage:
    .venv/bin/python scripts/compare_oos_bootstrap.py
"""
from __future__ import annotations

import logging
import os
import sqlite3
import sys
from pathlib import Path

import numpy as np

_PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from scripts.backtest_historical import run_backtest

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-8s %(name)s — %(message)s",
)
log = logging.getLogger(__name__)

N_BOOTSTRAP = 10_000
SEED = 42


def bootstrap_mean_ci(values: np.ndarray, n_boot: int, seed: int, alpha: float = 0.05):
    """Bootstrap confidence interval for the mean."""
    rng = np.random.default_rng(seed)
    n = len(values)
    means = np.empty(n_boot)
    for i in range(n_boot):
        idx = rng.integers(0, n, size=n)
        means[i] = values[idx].mean()
    lo = np.percentile(means, 100 * alpha / 2)
    hi = np.percentile(means, 100 * (1 - alpha / 2))
    return float(values.mean()), float(lo), float(hi)


def permutation_test_two_sample(
    a: np.ndarray, b: np.ndarray, n_perm: int, seed: int,
) -> float:
    """Two-sample permutation test for difference in means.

    H0: both samples come from the same distribution.
    H1: mean(b) > mean(a).
    Returns one-sided p-value.
    """
    rng = np.random.default_rng(seed)
    observed_diff = b.mean() - a.mean()
    pooled = np.concatenate([a, b])
    n_a = len(a)
    count = 0
    for _ in range(n_perm):
        rng.shuffle(pooled)
        perm_diff = pooled[n_a:].mean() - pooled[:n_a].mean()
        if perm_diff >= observed_diff:
            count += 1
    return count / n_perm


def run_model_backtest(artifact_dir: str, db_path: str) -> list:
    """Run OOS backtest with specific artifact dir."""
    os.environ["PAPERTRADE_B3_ARTIFACT_DIR"] = artifact_dir
    from backend.services import papertrade_b2_model_registry as reg
    reg.clear_registry_cache()

    conn = sqlite3.connect(db_path, timeout=20)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    bets = run_backtest(conn, min_season=2023)
    conn.close()
    return bets


def main():
    db_path = "database/avenor.db"

    # --- Run both backtests ---
    print("=" * 70)
    print("Running b3_v7 OOS backtest...")
    print("=" * 70)
    bets_v7 = run_model_backtest("ml_model/artifacts/b3_oos_v7", db_path)

    print("\n" + "=" * 70)
    print("Running b3_v8 OOS backtest...")
    print("=" * 70)
    bets_v8 = run_model_backtest("ml_model/artifacts/b3_oos_v8", db_path)

    # --- Build keyed lookup ---
    def bet_key(b):
        return (b["fixture_id"], b["market_id"], b["selection"])

    v7_keys = {bet_key(b) for b in bets_v7 if b["clv"] is not None}
    v8_keys = {bet_key(b) for b in bets_v8 if b["clv"] is not None}

    common = v7_keys & v8_keys
    v7_only_keys = v7_keys - common
    v8_only_keys = v8_keys - common

    v7_by_key = {bet_key(b): b for b in bets_v7 if b["clv"] is not None}
    v8_by_key = {bet_key(b): b for b in bets_v8 if b["clv"] is not None}

    # --- Extract arrays ---
    clv_v7_all = np.array([b["clv"] for b in bets_v7 if b["clv"] is not None])
    clv_v8_all = np.array([b["clv"] for b in bets_v8 if b["clv"] is not None])
    clv_v7_only = np.array([v7_by_key[k]["clv"] for k in v7_only_keys])
    clv_v8_only = np.array([v8_by_key[k]["clv"] for k in v8_only_keys])

    print("\n" + "=" * 70)
    print("STATISTICAL ANALYSIS (bootstrap=10,000, permutation=10,000)")
    print("=" * 70)

    # --- 1. Portfolio-level CLV ---
    print("\n--- 1. PORTFOLIO CLV (all bets) ---")
    mean_v7, lo_v7, hi_v7 = bootstrap_mean_ci(clv_v7_all, N_BOOTSTRAP, SEED)
    mean_v8, lo_v8, hi_v8 = bootstrap_mean_ci(clv_v8_all, N_BOOTSTRAP, SEED + 1)
    print(f"  b3_v7: {mean_v7*100:+.4f}%  95% CI [{lo_v7*100:+.4f}%, {hi_v7*100:+.4f}%]  n={len(clv_v7_all)}")
    print(f"  b3_v8: {mean_v8*100:+.4f}%  95% CI [{lo_v8*100:+.4f}%, {hi_v8*100:+.4f}%]  n={len(clv_v8_all)}")
    print(f"  Raw diff: {(mean_v8 - mean_v7)*100:+.4f}%")

    # Check CI overlap
    if lo_v8 > hi_v7:
        print(f"  CIs DO NOT overlap → strong evidence of improvement")
    elif mean_v8 > mean_v7:
        print(f"  CIs overlap but v8 mean > v7 mean → need permutation test")

    # --- 2. Permutation test on portfolio CLV ---
    print("\n--- 2. PERMUTATION TEST (portfolio-level) ---")
    p_perm = permutation_test_two_sample(clv_v7_all, clv_v8_all, N_BOOTSTRAP, SEED + 2)
    print(f"  H0: v7 and v8 portfolios drawn from same CLV distribution")
    print(f"  H1: v8 portfolio has higher mean CLV")
    print(f"  p-value = {p_perm:.4f}")
    print(f"  {'SIGNIFICANT at α=0.05' if p_perm < 0.05 else 'NOT significant at α=0.05'}")
    print(f"  {'SIGNIFICANT at α=0.01' if p_perm < 0.01 else 'NOT significant at α=0.01'}")

    # --- 3. Marginal bets analysis ---
    print(f"\n--- 3. MARGINAL BETS (what changed between models) ---")
    print(f"  Common bets (identical CLV):      {len(common)}")
    print(f"  v7-only bets (dropped by v8):     {len(v7_only_keys)}")
    print(f"  v8-only bets (added by v8):       {len(v8_only_keys)}")

    if len(clv_v7_only) > 0:
        m7o, lo7o, hi7o = bootstrap_mean_ci(clv_v7_only, N_BOOTSTRAP, SEED + 3)
        print(f"\n  v7-only CLV: {m7o*100:+.4f}%  95% CI [{lo7o*100:+.4f}%, {hi7o*100:+.4f}%]")
    if len(clv_v8_only) > 0:
        m8o, lo8o, hi8o = bootstrap_mean_ci(clv_v8_only, N_BOOTSTRAP, SEED + 4)
        print(f"  v8-only CLV: {m8o*100:+.4f}%  95% CI [{lo8o*100:+.4f}%, {hi8o*100:+.4f}%]")

    if len(clv_v7_only) > 0 and len(clv_v8_only) > 0:
        print(f"\n  Marginal improvement: v8 added bets with {m8o*100:+.4f}% CLV,")
        print(f"  v7 lost bets with {m7o*100:+.4f}% CLV")
        if m8o > m7o:
            print(f"  → v8 gained BETTER bets than it lost ({(m8o-m7o)*100:+.4f}% net)")
        else:
            print(f"  → v8 gained WORSE bets than it lost ({(m8o-m7o)*100:+.4f}% net)")

        # Permutation test on marginal bets
        p_marginal = permutation_test_two_sample(clv_v7_only, clv_v8_only, N_BOOTSTRAP, SEED + 5)
        print(f"  Permutation test (v8-added > v7-dropped): p={p_marginal:.4f}")

    # --- 4. Stake-weighted CLV ---
    print(f"\n--- 4. STAKE-WEIGHTED CLV ---")
    sw_v7 = np.array([(b["clv"], b["stake"]) for b in bets_v7 if b["clv"] is not None])
    sw_v8 = np.array([(b["clv"], b["stake"]) for b in bets_v8 if b["clv"] is not None])
    wclv_v7 = np.average(sw_v7[:, 0], weights=sw_v7[:, 1])
    wclv_v8 = np.average(sw_v8[:, 0], weights=sw_v8[:, 1])
    print(f"  b3_v7 stake-weighted CLV: {wclv_v7*100:+.4f}%")
    print(f"  b3_v8 stake-weighted CLV: {wclv_v8*100:+.4f}%")
    print(f"  Diff: {(wclv_v8 - wclv_v7)*100:+.4f}%")

    # --- 5. Per-market portfolio comparison ---
    print(f"\n--- 5. PER-MARKET PORTFOLIO CLV ---")
    market_names = {1: "M1 (1X2)", 5: "M5 (O/U)", 31: "M31 (AH)"}
    for mid in sorted(set(b["market_id"] for b in bets_v7)):
        m_v7 = np.array([b["clv"] for b in bets_v7 if b["market_id"] == mid and b["clv"] is not None])
        m_v8 = np.array([b["clv"] for b in bets_v8 if b["market_id"] == mid and b["clv"] is not None])
        if len(m_v7) < 20 or len(m_v8) < 20:
            continue
        mm_v7, mlo_v7, mhi_v7 = bootstrap_mean_ci(m_v7, N_BOOTSTRAP, SEED + mid)
        mm_v8, mlo_v8, mhi_v8 = bootstrap_mean_ci(m_v8, N_BOOTSTRAP, SEED + mid + 100)
        p_m = permutation_test_two_sample(m_v7, m_v8, N_BOOTSTRAP, SEED + mid + 200)
        name = market_names.get(mid, f"M{mid}")
        sig = "***" if p_m < 0.01 else ("**" if p_m < 0.05 else ("*" if p_m < 0.1 else ""))
        print(f"  {name}: v7={mm_v7*100:+.4f}% [{mlo_v7*100:+.4f}%,{mhi_v7*100:+.4f}%] n={len(m_v7)}")
        print(f"  {'':>10s} v8={mm_v8*100:+.4f}% [{mlo_v8*100:+.4f}%,{mhi_v8*100:+.4f}%] n={len(m_v8)}  p={p_m:.4f} {sig}")

    # --- 6. Per-league portfolio comparison ---
    print(f"\n--- 6. PER-LEAGUE PORTFOLIO CLV ---")
    league_names = {39: "PL", 78: "BuLi", 140: "LaLiga", 135: "SerieA",
                    88: "Erediv", 61: "Ligue1", 203: "Süper", 94: "Primeira"}
    for lid in sorted(set(b["league_id"] for b in bets_v7)):
        l_v7 = np.array([b["clv"] for b in bets_v7 if b["league_id"] == lid and b["clv"] is not None])
        l_v8 = np.array([b["clv"] for b in bets_v8 if b["league_id"] == lid and b["clv"] is not None])
        if len(l_v7) < 20 or len(l_v8) < 20:
            continue
        lm_v7, llo_v7, lhi_v7 = bootstrap_mean_ci(l_v7, N_BOOTSTRAP, SEED + lid)
        lm_v8, llo_v8, lhi_v8 = bootstrap_mean_ci(l_v8, N_BOOTSTRAP, SEED + lid + 100)
        p_l = permutation_test_two_sample(l_v7, l_v8, N_BOOTSTRAP, SEED + lid + 200)
        name = league_names.get(lid, f"L{lid}")
        sig = "***" if p_l < 0.01 else ("**" if p_l < 0.05 else ("*" if p_l < 0.1 else ""))
        diff = (lm_v8 - lm_v7) * 100
        print(f"  {name:10s}: v7={lm_v7*100:+.4f}% v8={lm_v8*100:+.4f}% diff={diff:+.4f}% p={p_l:.4f} {sig}")

    # --- Summary ---
    print(f"\n{'=' * 70}")
    print("CONCLUSION")
    print(f"{'=' * 70}")
    print(f"Portfolio CLV: v7={mean_v7*100:+.4f}% → v8={mean_v8*100:+.4f}% (Δ={((mean_v8-mean_v7)*100):+.4f}%)")
    print(f"Permutation test p-value: {p_perm:.4f}")
    if p_perm < 0.05:
        print(f"VERDICT: b3_v8 (ELO) produces a STATISTICALLY SIGNIFICANT improvement.")
    elif p_perm < 0.10:
        print(f"VERDICT: Suggestive improvement but not significant at α=0.05 (p={p_perm:.4f}).")
        print(f"  With ~11K bets, a +{(mean_v8-mean_v7)*100:.2f}% shift is economically meaningful")
        print(f"  but may need more data to confirm statistically.")
    else:
        print(f"VERDICT: No statistically significant difference (p={p_perm:.4f}).")
        print(f"  The +{(mean_v8-mean_v7)*100:.2f}% observed improvement could be sampling noise.")


if __name__ == "__main__":
    main()
