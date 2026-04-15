#!/usr/bin/env python3
"""Historical backtest using Pinnacle odds from football-data.co.uk.

Simulates the full papertrade pipeline on historical fixtures:
  1. For each finished fixture with Pinnacle odds
  2. Get model probability predictions (B3 v5)
  3. Devig Pinnacle opening odds → fair probability
  4. Calculate edge (model prob vs fair prob)
  5. Apply pick thresholds + Kelly sizing
  6. Settle against actual results
  7. Compute CLV using Pinnacle closing odds

Markets: M1 (1X2), M5 (O/U 2.5). M10/M31 derive from M1.

Usage:
  # Full backtest (all leagues, all seasons)
  python scripts/backtest_historical.py

  # Single league
  python scripts/backtest_historical.py --league-id 39

  # Specific season range
  python scripts/backtest_historical.py --min-season 2023 --max-season 2024

  # Verbose output
  python scripts/backtest_historical.py -v
"""
from __future__ import annotations

import argparse
import logging
import math
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

_PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from backend.devig import power_devig
from backend.ml.b2.dataset import load_ft_fixture_rows
from backend.ml.b3.dataset import (
    _build_referee_profiles,
    _load_fixture_referee_map,
    _load_stats_lookup_from_db,
    build_feature_rows,
)
from backend.ml.b3.elo import compute_elo_state
from backend.services.papertrade_b2_model_registry import get_market_bundle
from backend.services.value_report_service import (
    _decode_model_probs,
    _derive_asian_handicap_probs,
    predict_b2_market_probs,
)

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants (mirror papertrade pipeline)
# ---------------------------------------------------------------------------

MIN_EDGE = 0.03
MIN_EV = 0.02
MIN_ODDS = 1.10
MAX_ODDS = 8.0
KELLY_FRACTION = 0.125  # 1/8 Kelly
MAX_STAKE_FRACTION = 0.03

SOURCE_OPENING = "pinnacle_fdc"
SOURCE_CLOSING = "pinnacle_fdc_close"
PINNACLE_BK = 4

# Markets to backtest.
BACKTEST_MARKETS = [1, 5, 31]

# Empirical 1xBet vs Pinnacle spread (from 1,484 matched pairs).
# Positive = 1xBet offers higher odds than Pinnacle.
XBET_SPREAD_BY_MARKET = {
    1: 0.0195,   # M1: 1xBet +1.95% vs Pinnacle (softer on 1X2)
    5: -0.0161,  # M5: 1xBet -1.61% vs Pinnacle (tighter on O/U)
}
# Per-odds-range spread (all markets combined, from empirical data).
XBET_SPREAD_BY_ODDS_RANGE = {
    (1.0, 1.5): -0.0172,
    (1.5, 2.0): -0.0121,
    (2.0, 3.0): -0.0196,
    (3.0, 5.0): -0.0039,
    (5.0, 99.0): +0.0341,
}


def estimate_xbet_odds(pinnacle_odds: float, market_id: int) -> float:
    """Estimate 1xBet execution odds from Pinnacle odds using empirical spread."""
    spread = XBET_SPREAD_BY_MARKET.get(market_id, 0.0)
    return pinnacle_odds * (1.0 + spread)


# ---------------------------------------------------------------------------
# Kelly
# ---------------------------------------------------------------------------


def kelly_fraction_calc(model_prob: float, odds: float) -> float:
    """1/8 Kelly, capped at MAX_STAKE_FRACTION."""
    p = max(0.0, min(1.0, model_prob))
    b = odds - 1.0
    if b <= 0:
        return 0.0
    q = 1.0 - p
    fk = (p * b - q) / b
    if fk <= 0:
        return 0.0
    return min(fk * KELLY_FRACTION, MAX_STAKE_FRACTION)


# ---------------------------------------------------------------------------
# Settlement
# ---------------------------------------------------------------------------


def settle_m1(selection: str, goals_home: int, goals_away: int) -> Optional[int]:
    """Return 1=win, 0=loss for Market 1."""
    if selection == "home":
        return 1 if goals_home > goals_away else 0
    if selection == "draw":
        return 1 if goals_home == goals_away else 0
    if selection == "away":
        return 1 if goals_away > goals_home else 0
    return None


def settle_m5(selection: str, goals_home: int, goals_away: int, line: float = 2.5) -> Optional[int]:
    """Return 1=win, 0=loss for Market 5 O/U."""
    total = goals_home + goals_away
    if selection == "over":
        return 1 if total > line else 0
    if selection == "under":
        return 1 if total < line else 0
    return None


def _ah_single_line(
    goals_home: int, goals_away: int, side: str, line: float,
) -> Optional[int]:
    """Settle a single AH line. Returns 1/0/None (push)."""
    if side == "home":
        adjusted = goals_home + line - goals_away
    else:
        adjusted = goals_away + line - goals_home
    if abs(adjusted) < 1e-9:
        return None
    return 1 if adjusted > 0 else 0


def settle_m31(
    selection: str,
    goals_home: int,
    goals_away: int,
    line: float,
    stake: float,
    odds: float,
) -> Tuple[Optional[int], float]:
    """Settle Asian Handicap. Returns (result, roi).

    ``line`` is the home handicap from the DB. For away selections, it's
    negated so that _ah_single_line applies the correct adjustment.
    Quarter lines are split into two half-lines.
    """
    side = selection  # "home" or "away"
    signed_line = line if side == "home" else -line

    remainder = abs(signed_line) % 0.5
    is_quarter = 0.1 < remainder < 0.4

    if is_quarter:
        lower = math.floor(signed_line * 2) / 2.0
        upper = math.ceil(signed_line * 2) / 2.0
        r1 = _ah_single_line(goals_home, goals_away, side, lower)
        r2 = _ah_single_line(goals_home, goals_away, side, upper)
        if r1 == 1 and r2 == 1:
            return 1, stake * (odds - 1.0)
        if r1 == 0 and r2 == 0:
            return 0, -stake
        roi = 0.0
        for r in (r1, r2):
            if r == 1:
                roi += 0.5 * stake * (odds - 1.0)
            elif r == 0:
                roi -= 0.5 * stake
        result = 1 if roi > 0 else (0 if roi < 0 else None)
        return result, roi
    else:
        r = _ah_single_line(goals_home, goals_away, side, signed_line)
        if r is None:
            return None, 0.0
        roi = stake * (odds - 1.0) if r == 1 else -stake
        return r, roi


# ---------------------------------------------------------------------------
# Data loading
# ---------------------------------------------------------------------------


def load_backtest_fixtures(
    conn: sqlite3.Connection,
    league_ids: Optional[List[int]] = None,
    min_season: int = 2020,
    max_season: int = 2025,
) -> List[Dict[str, Any]]:
    """Load finished fixtures that have Pinnacle opening odds."""
    where_clauses = [
        "fr.status = 'FT'",
        "fr.goals_home IS NOT NULL",
        "fr.goals_away IS NOT NULL",
        f"fr.season >= {min_season}",
        f"fr.season <= {max_season}",
    ]
    if league_ids:
        ids_str = ",".join(str(i) for i in league_ids)
        where_clauses.append(f"fr.league_id IN ({ids_str})")

    query = f"""
        SELECT DISTINCT fr.fixture_id, fr.league_id, fr.season,
               fr.home_team, fr.away_team, fr.goals_home, fr.goals_away,
               fr.kickoff_utc
        FROM fixtures_results fr
        JOIN odds_snapshots os ON os.fixture_id = fr.fixture_id
            AND os.source = '{SOURCE_OPENING}'
            AND os.bookmaker_id = {PINNACLE_BK}
        WHERE {' AND '.join(where_clauses)}
        ORDER BY fr.kickoff_utc
    """
    rows = conn.execute(query).fetchall()
    return [
        {
            "fixture_id": r[0],
            "league_id": r[1],
            "season": r[2],
            "home_team": r[3],
            "away_team": r[4],
            "goals_home": r[5],
            "goals_away": r[6],
            "kickoff_utc": r[7],
        }
        for r in rows
    ]


def load_pinnacle_odds(
    conn: sqlite3.Connection,
    fixture_id: int,
    market_id: int,
    source: str,
) -> Dict[str, float]:
    """Load Pinnacle odds for a fixture+market.

    Returns {selection_key: odds_value}.
    """
    rows = conn.execute(
        """
        SELECT selection_key, odds FROM odds_snapshots
        WHERE fixture_id = ? AND market_id = ? AND bookmaker_id = ? AND source = ?
        """,
        (fixture_id, market_id, PINNACLE_BK, source),
    ).fetchall()
    return {r[0]: r[1] for r in rows}


def load_m31_odds_with_line(
    conn: sqlite3.Connection,
    fixture_id: int,
    source: str,
) -> Tuple[Dict[str, float], Optional[float]]:
    """Load M31 Pinnacle odds and the handicap line.

    Returns ({selection_key: odds}, line) where line is the home handicap.
    """
    rows = conn.execute(
        """
        SELECT selection_key, odds, line FROM odds_snapshots
        WHERE fixture_id = ? AND market_id = 31 AND bookmaker_id = ? AND source = ?
        """,
        (fixture_id, PINNACLE_BK, source),
    ).fetchall()
    if not rows:
        return {}, None
    odds_dict = {r[0]: r[1] for r in rows}
    line = rows[0][2]  # same line for both home/away
    return odds_dict, line


# ---------------------------------------------------------------------------
# Backtest core
# ---------------------------------------------------------------------------


def backtest_fixture_market(
    conn: sqlite3.Connection,
    fixture: Dict[str, Any],
    market_id: int,
    simulate_xbet: bool = False,
    model_probs: Optional[Dict[str, float]] = None,
) -> List[Dict[str, Any]]:
    """Run backtest for one fixture × one market.

    When simulate_xbet=True, execution odds are adjusted by the empirical
    1xBet vs Pinnacle spread. Reference (devig) still uses Pinnacle.

    If ``model_probs`` is provided, skips the per-fixture model prediction
    (used by the optimized batch-prediction path in ``run_backtest``).

    Returns list of simulated bets (may be empty if no edge found).
    """
    results = []
    fid = fixture["fixture_id"]

    # --- M31: derive probabilities from M1 model + load line-aware odds ---
    if market_id == 31:
        return _backtest_m31(conn, fixture, simulate_xbet)

    # 1. Get model predictions (use pre-computed if available).
    if model_probs is None:
        try:
            model_probs, model_err = predict_b2_market_probs(conn, fixture_id=fid, market_id=market_id)
        except Exception as exc:
            log.debug("Model prediction failed for fixture %s market %s: %s", fid, market_id, exc)
            return results

    if not model_probs:
        return results

    # 2. Get Pinnacle opening odds.
    opening_odds = load_pinnacle_odds(conn, fid, market_id, SOURCE_OPENING)
    if not opening_odds:
        return results

    # 3. Devig Pinnacle odds → fair probabilities.
    implied = {sel: 1.0 / odds for sel, odds in opening_odds.items()}
    try:
        fair_probs = power_devig(implied)
    except Exception:
        total = sum(implied.values())
        if total <= 0:
            return results
        fair_probs = {sel: p / total for sel, p in implied.items()}

    # 4. Get closing odds for CLV.
    closing_odds = load_pinnacle_odds(conn, fid, market_id, SOURCE_CLOSING)

    # 5. Evaluate each selection.
    for sel, model_prob in model_probs.items():
        if sel not in opening_odds or sel not in fair_probs:
            continue

        pinnacle_odds = opening_odds[sel]
        fair_prob = fair_probs[sel]

        # Execution odds: Pinnacle (baseline) or simulated 1xBet.
        exec_odds = estimate_xbet_odds(pinnacle_odds, market_id) if simulate_xbet else pinnacle_odds

        # Edge: model probability advantage over Pinnacle fair probability.
        # In the backtest, exec_odds = Pinnacle odds (same book), so the
        # odds-ratio edge (exec/fair - 1) is always ~-2% (Pinnacle margin).
        # The model-based edge captures the model's belief vs the market.
        edge = model_prob - fair_prob
        # EV uses execution odds (where you'd actually place the bet).
        ev_market = model_prob * exec_odds - 1.0

        if ev_market < MIN_EV or edge < MIN_EDGE:
            continue
        if exec_odds < MIN_ODDS or exec_odds > MAX_ODDS:
            continue

        # Kelly sizing uses execution odds.
        stake = kelly_fraction_calc(model_prob, exec_odds)
        if stake <= 0:
            continue

        # Settle.
        if market_id == 1:
            result = settle_m1(sel, fixture["goals_home"], fixture["goals_away"])
        elif market_id == 5:
            result = settle_m5(sel, fixture["goals_home"], fixture["goals_away"])
        else:
            result = None

        if result is None:
            continue

        roi = stake * (exec_odds - 1.0) if result == 1 else -stake

        # CLV (vs Pinnacle closing — always uses Pinnacle).
        clv = None
        if closing_odds and sel in closing_odds:
            close_val = closing_odds[sel]
            if close_val > 0 and exec_odds > 0:
                clv = math.log(close_val / exec_odds)

        results.append({
            "fixture_id": fixture["fixture_id"],
            "league_id": fixture["league_id"],
            "season": fixture["season"],
            "market_id": market_id,
            "selection": sel,
            "model_prob": round(model_prob, 4),
            "fair_prob": round(fair_prob, 4),
            "odds": exec_odds,
            "edge": round(edge, 4),
            "ev_market": round(ev_market, 4),
            "stake": round(stake, 6),
            "result": result,
            "roi": round(roi, 6),
            "clv": round(clv, 4) if clv is not None else None,
        })

    return results


def _backtest_m31(
    conn: sqlite3.Connection,
    fixture: Dict[str, Any],
    simulate_xbet: bool = False,
    m1_probs: Optional[Dict[str, float]] = None,
) -> List[Dict[str, Any]]:
    """Backtest M31 (Asian Handicap) for one fixture.

    M31 derives probabilities from M1 model output + handicap line.
    Settlement handles quarter-lines (half win/loss).

    If ``m1_probs`` is provided, skips the per-fixture M1 prediction
    (used by the optimized batch-prediction path in ``run_backtest``).
    """
    results: List[Dict[str, Any]] = []
    fid = fixture["fixture_id"]

    # 1. Get M1 model probabilities (M31 derives from M1).
    if m1_probs is None:
        try:
            m1_probs, m1_err = predict_b2_market_probs(conn, fixture_id=fid, market_id=1)
        except Exception:
            return results
    if not m1_probs:
        return results

    # 2. Load M31 Pinnacle odds + line.
    opening_odds, ah_line = load_m31_odds_with_line(conn, fid, SOURCE_OPENING)
    if not opening_odds or ah_line is None:
        return results

    # 3. Derive AH probabilities from M1 probs + line.
    ah_probs = _derive_asian_handicap_probs(m1_probs, ah_line)
    # ah_probs keys: "home_cover", "away_cover" → map to our "home", "away"
    model_probs = {
        "home": ah_probs.get("home_cover", 0.5),
        "away": ah_probs.get("away_cover", 0.5),
    }

    # 4. Devig Pinnacle AH odds → fair probabilities.
    implied = {sel: 1.0 / odds for sel, odds in opening_odds.items()}
    try:
        fair_probs = power_devig(implied)
    except Exception:
        total = sum(implied.values())
        if total <= 0:
            return results
        fair_probs = {sel: p / total for sel, p in implied.items()}

    # 5. Get closing odds for CLV.
    closing_odds, _ = load_m31_odds_with_line(conn, fid, SOURCE_CLOSING)

    # 6. Evaluate each selection.
    for sel in ("home", "away"):
        if sel not in opening_odds or sel not in fair_probs:
            continue

        model_prob = model_probs[sel]
        pinnacle_odds = opening_odds[sel]
        fair_prob = fair_probs[sel]

        exec_odds = estimate_xbet_odds(pinnacle_odds, 31) if simulate_xbet else pinnacle_odds

        edge = model_prob - fair_prob
        ev_market = model_prob * exec_odds - 1.0

        if ev_market < MIN_EV or edge < MIN_EDGE:
            continue
        if exec_odds < MIN_ODDS or exec_odds > MAX_ODDS:
            continue

        stake = kelly_fraction_calc(model_prob, exec_odds)
        if stake <= 0:
            continue

        # AH settlement (handles quarter-lines, pushes).
        result, roi = settle_m31(
            sel, fixture["goals_home"], fixture["goals_away"],
            ah_line, stake, exec_odds,
        )
        if result is None:
            continue

        clv = None
        if closing_odds and sel in closing_odds:
            close_val = closing_odds[sel]
            if close_val > 0 and exec_odds > 0:
                clv = math.log(close_val / exec_odds)

        results.append({
            "fixture_id": fid,
            "league_id": fixture["league_id"],
            "season": fixture["season"],
            "market_id": 31,
            "selection": sel,
            "model_prob": round(model_prob, 4),
            "fair_prob": round(fair_prob, 4),
            "odds": exec_odds,
            "edge": round(edge, 4),
            "ev_market": round(ev_market, 4),
            "stake": round(stake, 6),
            "result": result,
            "roi": round(roi, 6),
            "clv": round(clv, 4) if clv is not None else None,
        })

    return results


def run_backtest(
    conn: sqlite3.Connection,
    league_ids: Optional[List[int]] = None,
    min_season: int = 2020,
    max_season: int = 2025,
    simulate_xbet: bool = False,
) -> List[Dict[str, Any]]:
    """Run full backtest across all fixtures and markets.

    Optimized pipeline:
      1. Pre-build features for all leagues in one pass per league (O(N) total,
         vs O(N²) when building per-fixture via ``build_runtime_feature_vector``).
      2. Batch-predict all fixtures per model in a single ``predict_proba`` call.
      3. Apply edge / Kelly / settle logic per fixture (unchanged from original).
    """
    t0 = time.monotonic()
    fixtures = load_backtest_fixtures(conn, league_ids, min_season, max_season)
    log.info("Loaded %d fixtures for backtest", len(fixtures))

    if not fixtures:
        return []

    # ------------------------------------------------------------------
    # Phase 1: Pre-build features (one pass per league)
    # ------------------------------------------------------------------
    backtest_fids = {f["fixture_id"] for f in fixtures}
    leagues_in_backtest = sorted(set(f["league_id"] for f in fixtures))

    log.info("Pre-building features for %d leagues...", len(leagues_in_backtest))
    t_feat = time.monotonic()
    stats_lookup = _load_stats_lookup_from_db(conn)
    referee_profiles = _build_referee_profiles(conn)
    fixture_referee_map = _load_fixture_referee_map(conn)

    feature_cache: Dict[int, Dict[str, Any]] = {}  # fixture_id → feature dict
    for lid in leagues_in_backtest:
        loaded = load_ft_fixture_rows(conn, league_id=lid)
        league_fixtures = loaded["fixtures"]
        elo_state = compute_elo_state(league_fixtures)
        feature_rows = build_feature_rows(
            league_fixtures,
            stats_lookup=stats_lookup,
            referee_profiles=referee_profiles,
            fixture_referee_map=fixture_referee_map,
            use_incremental_league_avg=False,  # matches runtime (static avg)
            elo_snapshots=elo_state.snapshots,
        )
        for row in feature_rows:
            if row["fixture_id"] in backtest_fids:
                feature_cache[row["fixture_id"]] = row

    log.info(
        "Features built for %d/%d fixtures in %.1fs",
        len(feature_cache), len(fixtures), time.monotonic() - t_feat,
    )

    # ------------------------------------------------------------------
    # Phase 2: Pre-load models + batch predict
    # ------------------------------------------------------------------
    # Models needed: M1 (for M1 bets + M31 derivation), M5.
    predictions: Dict[int, Dict[int, Dict[str, float]]] = {}  # fid → {mid → probs}

    for predict_mid in (1, 5):
        bundle, err = get_market_bundle(predict_mid)
        if bundle is None:
            log.warning("Could not load model for market %d: %s", predict_mid, err)
            continue

        metadata = bundle["metadata"]
        model = bundle["model"]
        feature_names = list(metadata.get("feature_names") or [])
        class_order = list(metadata.get("class_order") or [])

        # Collect feature rows preserving fixture order.
        ordered_fids: List[int] = []
        rows_for_predict: List[Dict[str, float]] = []
        for fixture in fixtures:
            fid = fixture["fixture_id"]
            fv = feature_cache.get(fid)
            if fv is not None:
                ordered_fids.append(fid)
                rows_for_predict.append(
                    {fn: float(fv.get(fn, 0.0)) for fn in feature_names}
                )

        if not rows_for_predict:
            continue

        log.info("Batch predicting M%d for %d fixtures...", predict_mid, len(rows_for_predict))
        t_pred = time.monotonic()
        X = pd.DataFrame(rows_for_predict, columns=feature_names)
        raw_proba = model.predict_proba(X)
        log.info("M%d batch prediction done in %.1fs", predict_mid, time.monotonic() - t_pred)

        for i, fid in enumerate(ordered_fids):
            decoded = _decode_model_probs(
                predict_mid,
                class_order=class_order,
                raw_proba=list(raw_proba[i]),
            )
            if decoded:
                predictions.setdefault(fid, {})[predict_mid] = decoded

    # ------------------------------------------------------------------
    # Phase 3: Apply edge / Kelly / settle (same logic as original)
    # ------------------------------------------------------------------
    all_bets: List[Dict[str, Any]] = []
    errors = 0

    for i, fixture in enumerate(fixtures):
        if (i + 1) % 500 == 0:
            log.info(
                "Progress: %d/%d fixtures processed, %d bets so far",
                i + 1, len(fixtures), len(all_bets),
            )

        fid = fixture["fixture_id"]
        fixture_preds = predictions.get(fid, {})

        for market_id in BACKTEST_MARKETS:
            try:
                if market_id == 31:
                    bets = _backtest_m31(
                        conn, fixture, simulate_xbet,
                        m1_probs=fixture_preds.get(1),
                    )
                else:
                    bets = backtest_fixture_market(
                        conn, fixture, market_id, simulate_xbet,
                        model_probs=fixture_preds.get(market_id),
                    )
                all_bets.extend(bets)
            except Exception as exc:
                errors += 1
                if errors <= 10:
                    log.warning(
                        "Error on fixture %s market %s: %s",
                        fixture["fixture_id"], market_id, exc,
                    )

    elapsed = time.monotonic() - t0
    log.info(
        "Backtest complete: %d bets from %d fixtures (%d errors) in %.1fs",
        len(all_bets), len(fixtures), errors, elapsed,
    )
    return all_bets


# ---------------------------------------------------------------------------
# Reporting
# ---------------------------------------------------------------------------


def print_report(bets: List[Dict[str, Any]]) -> None:
    """Print backtest summary report."""
    if not bets:
        print("No bets generated.")
        return

    total = len(bets)
    wins = sum(1 for b in bets if b["result"] == 1)
    losses = total - wins
    total_roi = sum(b["roi"] for b in bets)
    total_staked = sum(b["stake"] for b in bets)
    avg_odds = sum(b["odds"] for b in bets) / total
    avg_edge = sum(b["edge"] for b in bets) / total

    bets_with_clv = [b for b in bets if b["clv"] is not None]
    avg_clv = sum(b["clv"] for b in bets_with_clv) / len(bets_with_clv) if bets_with_clv else 0
    clv_positive_rate = sum(1 for b in bets_with_clv if b["clv"] > 0) / len(bets_with_clv) if bets_with_clv else 0

    print("\n" + "=" * 70)
    print("BACKTEST SUMMARY")
    print("=" * 70)
    print(f"Total bets:        {total}")
    print(f"Wins / Losses:     {wins} / {losses}  ({wins/total*100:.1f}% win rate)")
    print(f"Total staked:      {total_staked:.4f}  (as fraction of bankroll)")
    print(f"Total P&L:         {total_roi:+.4f}  ({total_roi/total_staked*100:+.1f}% ROI)" if total_staked > 0 else "")
    print(f"Avg odds:          {avg_odds:.2f}")
    print(f"Avg edge:          {avg_edge*100:.1f}%")
    print(f"Avg CLV:           {avg_clv:+.4f}  ({avg_clv*100:+.2f}%)" if bets_with_clv else "Avg CLV: N/A")
    print(f"CLV positive rate: {clv_positive_rate*100:.1f}%" if bets_with_clv else "")

    # Per-market breakdown.
    print("\n" + "-" * 70)
    print("PER-MARKET BREAKDOWN")
    print("-" * 70)
    market_names = {1: "M1 (1X2)", 5: "M5 (O/U 2.5)", 31: "M31 (Asian HC)"}
    for mid in sorted(set(b["market_id"] for b in bets)):
        mb = [b for b in bets if b["market_id"] == mid]
        mw = sum(1 for b in mb if b["result"] == 1)
        m_roi = sum(b["roi"] for b in mb)
        m_staked = sum(b["stake"] for b in mb)
        m_clv = [b for b in mb if b["clv"] is not None]
        m_avg_clv = sum(b["clv"] for b in m_clv) / len(m_clv) if m_clv else 0
        name = market_names.get(mid, f"M{mid}")
        roi_pct = m_roi / m_staked * 100 if m_staked > 0 else 0
        print(f"  {name}: {len(mb)} bets, {mw}/{len(mb)} wins ({mw/len(mb)*100:.1f}%), "
              f"ROI {roi_pct:+.1f}%, CLV {m_avg_clv:+.4f}")

    # Per-league breakdown.
    print("\n" + "-" * 70)
    print("PER-LEAGUE BREAKDOWN")
    print("-" * 70)
    league_names = {39: "Premier League", 78: "Bundesliga", 140: "La Liga", 135: "Serie A", 88: "Eredivisie", 61: "Ligue 1", 71: "Brasileirão", 203: "Süper Lig", 94: "Primeira Liga", 144: "Jupiler Pro League", 179: "Premiership (SCO)"}
    for lid in sorted(set(b["league_id"] for b in bets)):
        lb = [b for b in bets if b["league_id"] == lid]
        lw = sum(1 for b in lb if b["result"] == 1)
        l_roi = sum(b["roi"] for b in lb)
        l_staked = sum(b["stake"] for b in lb)
        l_clv = [b for b in lb if b["clv"] is not None]
        l_avg_clv = sum(b["clv"] for b in l_clv) / len(l_clv) if l_clv else 0
        name = league_names.get(lid, f"League {lid}")
        roi_pct = l_roi / l_staked * 100 if l_staked > 0 else 0
        print(f"  {name}: {len(lb)} bets, {lw}/{len(lb)} wins ({lw/len(lb)*100:.1f}%), "
              f"ROI {roi_pct:+.1f}%, CLV {l_avg_clv:+.4f}")

    # Per-season breakdown.
    print("\n" + "-" * 70)
    print("PER-SEASON BREAKDOWN")
    print("-" * 70)
    for season in sorted(set(b["season"] for b in bets)):
        sb = [b for b in bets if b["season"] == season]
        sw = sum(1 for b in sb if b["result"] == 1)
        s_roi = sum(b["roi"] for b in sb)
        s_staked = sum(b["stake"] for b in sb)
        roi_pct = s_roi / s_staked * 100 if s_staked > 0 else 0
        print(f"  {season}/{season+1}: {len(sb)} bets, {sw}/{len(sb)} wins ({sw/len(sb)*100:.1f}%), "
              f"ROI {roi_pct:+.1f}%")

    print("\n" + "=" * 70)
    print("NOTE: This backtest uses the current model on historical data.")
    print("The model was trained on this same data, so results are indicative,")
    print("not truly out-of-sample. CLV is the most reliable metric here —")
    print("consistently positive CLV indicates real predictive edge.")
    print("=" * 70)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main() -> None:
    parser = argparse.ArgumentParser(description="Historical backtest with Pinnacle odds")
    parser.add_argument("--league-id", type=int, help="Single league to backtest")
    parser.add_argument("--min-season", type=int, default=2020, help="Start season (default: 2020)")
    parser.add_argument("--max-season", type=int, default=2025, help="End season (default: 2025)")
    parser.add_argument("-v", "--verbose", action="store_true")
    parser.add_argument("--db", default="database/avenor.db")
    parser.add_argument(
        "--simulate-xbet",
        action="store_true",
        help="Simulate 1xBet execution odds using empirical spread vs Pinnacle",
    )
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)-8s %(name)s — %(message)s",
    )

    league_ids = [args.league_id] if args.league_id else None

    conn = sqlite3.connect(args.db, timeout=20)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    if args.simulate_xbet:
        print("MODE: Simulating 1xBet execution odds (empirical spread vs Pinnacle)")
        for mid, spread in sorted(XBET_SPREAD_BY_MARKET.items()):
            print(f"  Market {mid}: {spread:+.2%} spread")
        print()

    bets = run_backtest(conn, league_ids, args.min_season, args.max_season, simulate_xbet=args.simulate_xbet)
    print_report(bets)

    conn.close()


if __name__ == "__main__":
    main()
