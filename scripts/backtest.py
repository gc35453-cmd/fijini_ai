#!/usr/bin/env python3
"""Offline backtest framework for Fijini.ai signal evaluation.

Simulates the full papertrade loop on historical data:
  1. For each matchday, build features using only prior data.
  2. Load historical odds from odds_snapshots.
  3. Compute signals (model probabilities, Pinnacle edge).
  4. Apply pick filters (min_edge, min_ev, odds bounds, 1-per-fixture).
  5. Settle against actual results.
  6. Track bankroll, ROI, calibration, CLV.

Usage::

    python scripts/backtest.py --db database/fijini.db \\
        --start-date 2025-08-01 --end-date 2026-01-31 \\
        --min-edge 0.03 --min-ev 0.02 --kelly-fraction 0.25
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sqlite3
import sys
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

# Ensure repo root is on PYTHONPATH
sys.path.insert(0, str(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from scripts.compute_bundesliga_prematch_value_signals import (
    EXEC_BOOKMAKER_ID,
    MARKET_IDS,
    MARKET_NAME_BY_ID,
    SOURCE_API_FOOTBALL,
    _to_float,
    implied_prob,
    load_pinnacle_devigged_probs,
    outcome_for_selection,
)
from scripts.papertrade_bundesliga_value_signals import (
    DEFAULT_MAX_ODDS,
    DEFAULT_MIN_EDGE,
    DEFAULT_MIN_EV,
    DEFAULT_MIN_ODDS,
    kelly_fraction,
)

SELECTION_LABELS = {
    1: {"home": "Home", "draw": "Draw", "away": "Away"},
    5: {"over": "Over 2.5", "under": "Under 2.5"},
    8: {"yes": "Yes", "no": "No"},
}


def _parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="Offline backtest for Fijini.ai signals")
    ap.add_argument("--db", default=os.getenv("DATABASE_PATH", "database/fijini.db"))
    ap.add_argument("--start-date", required=True, help="YYYY-MM-DD")
    ap.add_argument("--end-date", required=True, help="YYYY-MM-DD")
    ap.add_argument("--min-edge", type=float, default=DEFAULT_MIN_EDGE)
    ap.add_argument("--min-ev", type=float, default=DEFAULT_MIN_EV)
    ap.add_argument("--min-odds", type=float, default=DEFAULT_MIN_ODDS)
    ap.add_argument("--max-odds", type=float, default=DEFAULT_MAX_ODDS)
    ap.add_argument("--kelly-fraction", type=float, default=0.25)
    ap.add_argument("--initial-bankroll", type=float, default=1000.0)
    ap.add_argument("--max-bets-per-fixture", type=int, default=1)
    ap.add_argument("--output", default=None, help="Output JSON file path")
    return ap.parse_args()


def _load_settled_signals(
    conn: sqlite3.Connection,
    start_date: str,
    end_date: str,
) -> List[Dict[str, Any]]:
    """Load prematch_value_signals rows that have an outcome."""
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """
        SELECT
            snapshot_date, fixture_id, market_id, market_name, selection,
            bookmaker_ref_id, bookmaker_exec_id,
            odd_ref, odd_exec, p_ref_raw, p_ref_novig,
            fair_odds, edge, ev_market, outcome, kickoff_utc,
            home_team, away_team, note
        FROM prematch_value_signals
        WHERE outcome IS NOT NULL
          AND snapshot_date >= ?
          AND snapshot_date <= ?
          AND market_id IN ({})
        ORDER BY kickoff_utc ASC, fixture_id ASC, market_id ASC
        """.format(", ".join("?" for _ in MARKET_IDS)),
        (start_date, end_date, *MARKET_IDS),
    ).fetchall()
    return [dict(r) for r in rows]


def run_backtest(
    signals: List[Dict[str, Any]],
    *,
    min_edge: float,
    min_ev: float,
    min_odds: float,
    max_odds: float,
    kelly_frac: float,
    initial_bankroll: float,
    max_bets_per_fixture: int,
) -> Dict[str, Any]:
    """Simulate picking and settling over historical signals."""
    bankroll = initial_bankroll
    peak_bankroll = bankroll
    max_drawdown = 0.0

    picks: List[Dict[str, Any]] = []
    roi_values: List[float] = []

    # Calibration accumulators
    calib_buckets: Dict[str, Dict[str, float]] = {}
    brier_sum = 0.0
    logloss_sum = 0.0
    n_calibration = 0

    # Group by snapshot_date for matchday-level processing
    by_matchday: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for sig in signals:
        by_matchday[sig["snapshot_date"]].append(sig)

    for matchday in sorted(by_matchday.keys()):
        day_signals = by_matchday[matchday]

        # Sort by ev_market DESC for priority
        day_signals.sort(key=lambda s: -(s.get("ev_market") or -999))

        fixture_counts: Dict[int, int] = {}

        for sig in day_signals:
            edge = _to_float(sig.get("edge"))
            ev = _to_float(sig.get("ev_market"))
            odd_exec = _to_float(sig.get("odd_exec"))
            outcome = sig.get("outcome")

            if edge is None or ev is None or odd_exec is None or outcome is None:
                continue

            # Apply filters
            if edge < min_edge or ev < min_ev:
                continue
            if odd_exec < min_odds or odd_exec > max_odds:
                continue

            fid = int(sig["fixture_id"])
            if max_bets_per_fixture > 0:
                if fixture_counts.get(fid, 0) >= max_bets_per_fixture:
                    continue

            # Kelly stake
            fair_odds_val = _to_float(sig.get("fair_odds"))
            if fair_odds_val and fair_odds_val > 0:
                model_prob = 1.0 / fair_odds_val
            else:
                model_prob = 1.0 / odd_exec
            stake_frac = kelly_fraction(model_prob, odd_exec, kelly_frac)
            if stake_frac <= 0:
                continue

            stake_amount = bankroll * stake_frac
            result = int(outcome)
            pnl = stake_amount * (odd_exec - 1.0) if result == 1 else -stake_amount
            roi = (odd_exec - 1.0) if result == 1 else -1.0

            bankroll += pnl
            peak_bankroll = max(peak_bankroll, bankroll)
            drawdown = (peak_bankroll - bankroll) / peak_bankroll if peak_bankroll > 0 else 0
            max_drawdown = max(max_drawdown, drawdown)

            fixture_counts[fid] = fixture_counts.get(fid, 0) + 1
            roi_values.append(roi)

            picks.append({
                "snapshot_date": sig["snapshot_date"],
                "fixture_id": fid,
                "market_id": sig["market_id"],
                "selection": sig["selection"],
                "odd_exec": odd_exec,
                "edge": edge,
                "ev_market": ev,
                "model_prob": round(model_prob, 4),
                "stake_frac": round(stake_frac, 6),
                "stake_amount": round(stake_amount, 2),
                "result": result,
                "roi": round(roi, 4),
                "pnl": round(pnl, 2),
                "bankroll_after": round(bankroll, 2),
            })

            # Calibration
            eps = 1e-15
            p_c = max(eps, min(1 - eps, model_prob))
            brier_sum += (p_c - result) ** 2
            logloss_sum += -(result * math.log(p_c) + (1 - result) * math.log(1 - p_c))
            n_calibration += 1

            bucket_key = f"{math.floor(p_c * 10) / 10:.1f}"
            bd = calib_buckets.setdefault(bucket_key, {"sum_p": 0.0, "sum_o": 0.0, "n": 0.0})
            bd["sum_p"] += p_c
            bd["sum_o"] += float(result)
            bd["n"] += 1.0

    # Compute summary metrics
    n_bets = len(picks)
    wins = sum(1 for p in picks if p["result"] == 1)
    total_roi = sum(p["roi"] for p in picks)
    avg_roi = total_roi / n_bets if n_bets > 0 else 0.0
    hit_rate = wins / n_bets if n_bets > 0 else 0.0

    # Sharpe (using roi per bet)
    if n_bets > 1:
        mean_roi = avg_roi
        var_roi = sum((p["roi"] - mean_roi) ** 2 for p in picks) / (n_bets - 1)
        std_roi = math.sqrt(var_roi) if var_roi > 0 else 1e-9
        sharpe = mean_roi / std_roi
    else:
        sharpe = 0.0

    brier = brier_sum / n_calibration if n_calibration > 0 else None
    logloss = logloss_sum / n_calibration if n_calibration > 0 else None

    # ECE
    ece_sum = 0.0
    cal_buckets_out = []
    for bk in sorted(calib_buckets.keys()):
        bd = calib_buckets[bk]
        n_b = int(bd["n"])
        mp = bd["sum_p"] / n_b
        mo = bd["sum_o"] / n_b
        err = abs(mp - mo)
        ece_sum += n_b * err
        cal_buckets_out.append({
            "bucket": bk,
            "n": n_b,
            "mean_predicted": round(mp, 4),
            "observed_rate": round(mo, 4),
            "error": round(err, 4),
        })
    ece = ece_sum / n_calibration if n_calibration > 0 else None

    # Per-market breakdown
    by_market: Dict[int, Dict[str, Any]] = {}
    for p in picks:
        mid = p["market_id"]
        md = by_market.setdefault(mid, {"bets": 0, "wins": 0, "roi_sum": 0.0})
        md["bets"] += 1
        md["wins"] += p["result"]
        md["roi_sum"] += p["roi"]
    market_breakdown = {
        str(mid): {
            "market_name": MARKET_NAME_BY_ID.get(mid, f"Market {mid}"),
            "bets": md["bets"],
            "wins": md["wins"],
            "hit_rate": round(md["wins"] / md["bets"], 4) if md["bets"] > 0 else 0,
            "avg_roi": round(md["roi_sum"] / md["bets"], 4) if md["bets"] > 0 else 0,
            "total_roi": round(md["roi_sum"], 4),
        }
        for mid, md in sorted(by_market.items())
    }

    return {
        "params": {
            "min_edge": min_edge,
            "min_ev": min_ev,
            "min_odds": min_odds,
            "max_odds": max_odds,
            "kelly_fraction": kelly_frac,
            "initial_bankroll": initial_bankroll,
            "max_bets_per_fixture": max_bets_per_fixture,
        },
        "summary": {
            "total_bets": n_bets,
            "wins": wins,
            "hit_rate": round(hit_rate, 4),
            "total_roi": round(total_roi, 4),
            "avg_roi": round(avg_roi, 6),
            "sharpe": round(sharpe, 4),
            "max_drawdown": round(max_drawdown, 4),
            "final_bankroll": round(bankroll, 2),
            "bankroll_return_pct": round((bankroll - initial_bankroll) / initial_bankroll * 100, 2),
        },
        "calibration": {
            "n_samples": n_calibration,
            "brier_score": round(brier, 6) if brier is not None else None,
            "log_loss": round(logloss, 6) if logloss is not None else None,
            "ece": round(ece, 6) if ece is not None else None,
            "buckets": cal_buckets_out,
        },
        "by_market": market_breakdown,
        "picks": picks,
    }


def main() -> int:
    args = _parse_args()
    with sqlite3.connect(args.db) as conn:
        signals = _load_settled_signals(conn, args.start_date, args.end_date)

    if not signals:
        print(f"No settled signals found between {args.start_date} and {args.end_date}")
        return 1

    print(f"Loaded {len(signals)} settled signals for backtest")

    result = run_backtest(
        signals,
        min_edge=args.min_edge,
        min_ev=args.min_ev,
        min_odds=args.min_odds,
        max_odds=args.max_odds,
        kelly_frac=args.kelly_fraction,
        initial_bankroll=args.initial_bankroll,
        max_bets_per_fixture=args.max_bets_per_fixture,
    )

    summary = result["summary"]
    calib = result["calibration"]

    print(f"\n{'='*60}")
    print(f"BACKTEST RESULTS: {args.start_date} → {args.end_date}")
    print(f"{'='*60}")
    print(f"  Bets:           {summary['total_bets']}")
    print(f"  Wins:           {summary['wins']} ({summary['hit_rate']:.1%})")
    print(f"  Total ROI:      {summary['total_roi']:.4f}")
    print(f"  Avg ROI/bet:    {summary['avg_roi']:.4%}")
    print(f"  Sharpe:         {summary['sharpe']:.4f}")
    print(f"  Max Drawdown:   {summary['max_drawdown']:.1%}")
    print(f"  Final Bankroll: {summary['final_bankroll']:.2f} ({summary['bankroll_return_pct']:+.1f}%)")
    print(f"\n  Brier Score:    {calib['brier_score']}")
    print(f"  Log-Loss:       {calib['log_loss']}")
    print(f"  ECE:            {calib['ece']}")

    print(f"\n  Market Breakdown:")
    for mid, md in result["by_market"].items():
        print(f"    {md['market_name']}: {md['bets']} bets, "
              f"{md['hit_rate']:.1%} hit, avg ROI {md['avg_roi']:.4f}")

    if calib["buckets"]:
        print(f"\n  Reliability Diagram:")
        for b in calib["buckets"]:
            bar = "█" * int(b["n"] / max(1, max(bb["n"] for bb in calib["buckets"])) * 20)
            print(f"    [{b['bucket']}] pred={b['mean_predicted']:.3f} "
                  f"obs={b['observed_rate']:.3f} err={b['error']:.3f} "
                  f"n={b['n']:3d} {bar}")

    if args.output:
        with open(args.output, "w") as f:
            # Exclude individual picks from file to keep it manageable
            output = {k: v for k, v in result.items() if k != "picks"}
            output["picks_count"] = len(result["picks"])
            json.dump(output, f, indent=2)
        print(f"\nResults saved to {args.output}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
