"""Opportunity Scanner — Betfair Robustness Audit (Fase 6c).

Toma las oportunidades offline detectables con Betfair Exchange como executable
(referencia: Pinnacle vía api_football) y aplica un cinturón de pruebas de
robustez: comisiones, sweep de threshold, buckets, concentración, bootstrap y
leave-one-out.

Read-only sobre ``database/avenor.db``. Sólo escribe en ``docs/audit_artifacts/``.
"""

from __future__ import annotations

import argparse
import json
import random
import sqlite3
import sys
from collections import defaultdict
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import opportunity_scanner_offline_replay as replay
from scripts.opportunity_scanner_offline_replay import Opportunity

ALLOWED_OUT_DIR = Path("docs/audit_artifacts")

BETFAIR_SOURCE = "betfair_exchange"
BETFAIR_BOOKMAKER_ID = 100
REFERENCE_SOURCE = ("api_football", 4)  # Pinnacle via api_football
UNSAFE_FOR_REAL_MONEY = {11}  # 1xBet

DEFAULT_MIN_EDGE = 0.04
DEFAULT_MIN_ODDS = 1.40
DEFAULT_MAX_ODDS = 8.00
COMMISSION_SCENARIOS = (0.00, 0.02, 0.05, 0.065)
THRESHOLD_SCENARIOS = (0.04, 0.06, 0.08, 0.10)
MAX_ODDS_CAPS = (4.00, 6.00, 8.00)
EDGE_BUCKETS = (
    ("04_06", 0.04, 0.06),
    ("06_10", 0.06, 0.10),
    ("10_20", 0.10, 0.20),
    ("20_plus", 0.20, float("inf")),
)
ODDS_BUCKETS = (
    ("1.40_2.00", 1.40, 2.00),
    ("2.00_2.50", 2.00, 2.50),
    ("2.50_4.00", 2.50, 4.00),
    ("4.00_8.00", 4.00, 8.00),
)

BOOTSTRAP_ITERATIONS = 5000
BOOTSTRAP_SEED = 20260515


# ---------------------------------------------------------------------------
# Detection (Betfair-only executable wrapper around 6b)
# ---------------------------------------------------------------------------


def detect_betfair(
    db_path: str,
    start_date: str | None,
    end_date: str | None,
    min_edge: float,
    min_odds: float,
    max_odds: float,
) -> tuple[list[Opportunity], dict[str, int]]:
    """Run 6b detection and keep only Betfair Exchange executable rows."""
    all_opps, skips = replay.detect(
        db_path, start_date, end_date, min_edge, min_odds, max_odds
    )
    betfair = [
        o
        for o in all_opps
        if o.executable_source == BETFAIR_SOURCE
        and o.executable_bookmaker_id == BETFAIR_BOOKMAKER_ID
    ]
    # Hard sanity: drop any row where reference and executable collapse
    for o in betfair:
        assert not (
            o.reference_source == BETFAIR_SOURCE
            and o.reference_bookmaker_id == BETFAIR_BOOKMAKER_ID
        ), "Betfair cannot be both reference and executable"
    return betfair, skips


# ---------------------------------------------------------------------------
# Commission, ROI helpers
# ---------------------------------------------------------------------------


def pnl_after_commission(opp: Opportunity, commission: float) -> float | None:
    """Apply commission only on winnings (Betfair-style)."""
    if opp.result is None or opp.simulated_pnl_flat_1u is None:
        return None
    raw = opp.simulated_pnl_flat_1u
    if raw <= 0:
        return raw
    return raw * (1.0 - commission)


def roi_with_commission(opps: list[Opportunity], commission: float) -> dict[str, Any]:
    settled = [o for o in opps if o.result is not None]
    if not settled:
        return {
            "settled_n": 0,
            "roi": 0.0,
            "total_pnl": 0.0,
            "win_rate": 0.0,
        }
    pnls = [pnl_after_commission(o, commission) for o in settled]
    pnls = [p for p in pnls if p is not None]
    wins = sum(1 for o in settled if o.result == 1)
    total = sum(pnls)
    return {
        "settled_n": len(settled),
        "roi": round(total / len(settled), 4),
        "total_pnl": round(total, 4),
        "win_rate": round(wins / len(settled), 4),
    }


def _summary(opps: list[Opportunity], commission: float = 0.0) -> dict[str, Any]:
    settled = [o for o in opps if o.result is not None]
    ordered = sorted(settled, key=lambda o: (o.kickoff_utc or "", o.fixture_id))
    pnl_series = [pnl_after_commission(o, commission) or 0.0 for o in ordered]
    wins = sum(1 for o in settled if o.result == 1)
    edges = [o.edge for o in opps]
    odds = [o.offered_odds for o in opps]
    return {
        "opportunities_n": len(opps),
        "settled_n": len(settled),
        "wins_n": wins,
        "win_rate": round(wins / len(settled), 4) if settled else 0.0,
        "roi_gross": (
            round(
                sum((o.simulated_pnl_flat_1u or 0.0) for o in ordered) / len(settled), 4
            )
            if settled
            else 0.0
        ),
        "roi_after_commission": (
            round(sum(pnl_series) / len(settled), 4) if settled else 0.0
        ),
        "total_pnl_after_commission": round(sum(pnl_series), 4),
        "avg_edge": round(sum(edges) / len(edges), 4) if edges else 0.0,
        "avg_offered_odds": round(sum(odds) / len(odds), 4) if odds else 0.0,
        "max_drawdown_unit": round(replay._max_drawdown(pnl_series), 4),
        "longest_losing_streak": replay._longest_losing_streak(
            [o.result for o in ordered if o.result is not None]
        ),
    }


# ---------------------------------------------------------------------------
# Buckets
# ---------------------------------------------------------------------------


def _by_edge_bucket(opps: list[Opportunity], commission: float) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for label, lo, hi in EDGE_BUCKETS:
        bucket = [o for o in opps if lo <= o.edge < hi]
        s = _summary(bucket, commission)
        out.append({"bucket": label, "range": [lo, hi], **s})
    return out


def _by_odds_bucket(opps: list[Opportunity], commission: float) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for label, lo, hi in ODDS_BUCKETS:
        bucket = [o for o in opps if lo <= o.offered_odds < hi]
        s = _summary(bucket, commission)
        out.append({"bucket": label, "range": [lo, hi], **s})
    return out


def _threshold_sweep(
    opps: list[Opportunity], commission: float
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for thr in THRESHOLD_SCENARIOS:
        subset = [o for o in opps if o.edge >= thr]
        s = _summary(subset, commission)
        out.append({"min_edge": thr, **s})
    return out


def _max_odds_caps(opps: list[Opportunity], commission: float) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for cap in MAX_ODDS_CAPS:
        subset = [o for o in opps if o.offered_odds <= cap]
        s = _summary(subset, commission)
        out.append({"max_odds": cap, **s})
    return out


# ---------------------------------------------------------------------------
# Concentration
# ---------------------------------------------------------------------------


def _concentration(opps: list[Opportunity], commission: float) -> dict[str, Any]:
    settled = [o for o in opps if o.result is not None]
    if not settled:
        return {"settled_n": 0}
    pnls = [pnl_after_commission(o, commission) or 0.0 for o in settled]
    total = sum(pnls)
    sorted_desc = sorted(pnls, reverse=True)
    sorted_asc = sorted(pnls)
    top5 = sum(sorted_desc[:5])
    top10 = sum(sorted_desc[:10])
    biggest_win = sorted_desc[0] if sorted_desc else 0.0
    biggest_loss = sorted_asc[0] if sorted_asc else 0.0
    n = len(settled)

    def _roi_excluding(values: list[float]) -> float:
        # exclude indices represented by 'values' from the head of sorted_desc
        remaining = sorted_desc[len(values) :]
        if not remaining:
            return 0.0
        return sum(remaining) / len(remaining)

    return {
        "settled_n": n,
        "total_pnl": round(total, 4),
        "roi": round(total / n, 4),
        "top5_pnl": round(top5, 4),
        "top5_share_of_total_pnl": round(top5 / total, 4) if total else None,
        "top10_pnl": round(top10, 4),
        "top10_share_of_total_pnl": round(top10 / total, 4) if total else None,
        "roi_excluding_top5_wins": round(_roi_excluding(sorted_desc[:5]), 4),
        "roi_excluding_top10_wins": round(_roi_excluding(sorted_desc[:10]), 4),
        "biggest_win_pnl": round(biggest_win, 4),
        "biggest_loss_pnl": round(biggest_loss, 4),
        "biggest_win_share_of_total_pnl": (
            round(biggest_win / total, 4) if total else None
        ),
    }


# ---------------------------------------------------------------------------
# Bootstrap
# ---------------------------------------------------------------------------


def bootstrap_roi(
    opps: list[Opportunity],
    commission: float,
    iterations: int = BOOTSTRAP_ITERATIONS,
    seed: int = BOOTSTRAP_SEED,
) -> dict[str, Any]:
    settled = [o for o in opps if o.result is not None]
    if not settled:
        return {
            "iterations": 0,
            "n": 0,
            "roi_mean": 0.0,
            "ci95_low": 0.0,
            "ci95_high": 0.0,
            "ci99_low": 0.0,
            "ci99_high": 0.0,
            "p_roi_positive": 0.0,
            "p_roi_positive_after_5pct_commission": 0.0,
        }
    pnls_gross = [o.simulated_pnl_flat_1u or 0.0 for o in settled]
    pnls_comm = [pnl_after_commission(o, commission) or 0.0 for o in settled]
    pnls_5pct = [pnl_after_commission(o, 0.05) or 0.0 for o in settled]
    rng = random.Random(seed)
    n = len(settled)
    rois_comm: list[float] = []
    pos_gross = 0
    pos_5pct = 0
    for _ in range(iterations):
        idx = [rng.randrange(n) for _ in range(n)]
        roi_comm = sum(pnls_comm[i] for i in idx) / n
        roi_gross = sum(pnls_gross[i] for i in idx) / n
        roi_5 = sum(pnls_5pct[i] for i in idx) / n
        rois_comm.append(roi_comm)
        if roi_gross > 0:
            pos_gross += 1
        if roi_5 > 0:
            pos_5pct += 1
    rois_comm.sort()

    def _pct(p: float) -> float:
        if not rois_comm:
            return 0.0
        idx = int(round(p * (len(rois_comm) - 1)))
        return rois_comm[idx]

    return {
        "iterations": iterations,
        "n": n,
        "commission": commission,
        "roi_mean": round(sum(rois_comm) / iterations, 4),
        "ci95_low": round(_pct(0.025), 4),
        "ci95_high": round(_pct(0.975), 4),
        "ci99_low": round(_pct(0.005), 4),
        "ci99_high": round(_pct(0.995), 4),
        "p_roi_positive_gross": round(pos_gross / iterations, 4),
        "p_roi_positive_after_5pct_commission": round(pos_5pct / iterations, 4),
    }


# ---------------------------------------------------------------------------
# Leave-one-out
# ---------------------------------------------------------------------------


def _leave_one_out(
    opps: list[Opportunity],
    key_fn: Callable[[Opportunity], Any],
    commission: float,
) -> list[dict[str, Any]]:
    keys = sorted(
        {key_fn(o) for o in opps if key_fn(o) is not None}, key=lambda x: str(x)
    )
    out: list[dict[str, Any]] = []
    for k in keys:
        subset = [o for o in opps if key_fn(o) != k]
        s = _summary(subset, commission)
        s["excluded"] = k
        out.append(s)
    return out


# ---------------------------------------------------------------------------
# Sanity checks
# ---------------------------------------------------------------------------


def _mapping_sanity(opps: list[Opportunity]) -> dict[str, Any]:
    bad_self = sum(
        1
        for o in opps
        if o.reference_source == o.executable_source
        and o.reference_bookmaker_id == o.executable_bookmaker_id
    )
    bad_market_key = sum(
        1
        for o in opps
        if (o.market_id == 1 and o.market_key != "match_1x2")
        or (o.market_id == 5 and o.market_key != "ou_2_5")
    )
    bad_m5_line = sum(
        1 for o in opps if o.market_id == 5 and abs((o.line or -1) - 2.5) > 1e-9
    )
    unsafe_marked_real = sum(
        1 for o in opps if o.executable_bookmaker_id in UNSAFE_FOR_REAL_MONEY
    )
    invented_clv = sum(1 for o in opps if o.clv is not None and o.closing_odds is None)
    return {
        "self_comparison_count": bad_self,
        "wrong_market_key_count": bad_market_key,
        "wrong_m5_line_count": bad_m5_line,
        "unsafe_bookmaker_as_real_money_candidate": unsafe_marked_real,
        "invented_clv_rows": invented_clv,
        "all_executable_is_betfair": all(
            o.executable_source == BETFAIR_SOURCE
            and o.executable_bookmaker_id == BETFAIR_BOOKMAKER_ID
            for o in opps
        ),
    }


def _settlement_sanity(opps: list[Opportunity]) -> dict[str, Any]:
    # Cross-check settlement using fresh recomputation (function reuse)
    # We just count how many opps have inconsistent result vs sim_status string
    mismatches = 0
    for o in opps:
        if o.result == 1 and o.sim_status != "SIM_SETTLED_WIN":
            mismatches += 1
        elif o.result == 0 and o.sim_status != "SIM_SETTLED_LOSS":
            mismatches += 1
        elif o.result is None and o.sim_status not in {
            "SIM_NO_RESULT",
            "SIM_VOID_OR_UNKNOWN",
        }:
            mismatches += 1
    return {
        "n": len(opps),
        "result_status_mismatches": mismatches,
    }


# ---------------------------------------------------------------------------
# Decision
# ---------------------------------------------------------------------------


def decide(
    baseline: dict[str, Any],
    with_5pct: dict[str, Any],
    bootstrap_5pct: dict[str, Any],
    concentration_5pct: dict[str, Any],
    loo_market: list[dict[str, Any]],
    has_realtime_validation: bool,
) -> dict[str, Any]:
    settled = baseline["settled_n"]
    roi_5 = with_5pct.get("roi", with_5pct.get("roi_after_commission", 0.0))
    ci_low = bootstrap_5pct["ci95_low"]
    p_pos_5 = bootstrap_5pct["p_roi_positive_after_5pct_commission"]
    roi_excl_top5 = concentration_5pct.get("roi_excluding_top5_wins", 0.0)
    loo_negative = (
        any(s["roi_after_commission"] <= 0 for s in loo_market) if loo_market else True
    )

    if settled < 50 or roi_5 <= 0:
        primary = "BETFAIR_NO_SIGNAL"
        reason = (
            f"settled={settled} < 50 or ROI@5%={roi_5:+.4f} <= 0 — sin señal robusta."
        )
    elif (ci_low > 0 or p_pos_5 >= 0.90) and roi_excl_top5 > 0 and not loo_negative:
        primary = "BETFAIR_ROBUST_PROMISING"
        reason = (
            f"settled={settled}, ROI@5%={roi_5:+.4f}, CI95_low={ci_low:+.4f}, "
            f"P(ROI>0|5%)={p_pos_5:.2f}, ROI_excl_top5={roi_excl_top5:+.4f}, "
            "leave-one-market-out estable."
        )
    else:
        primary = "BETFAIR_WEAK_PROMISING"
        reason = (
            f"settled={settled}, ROI@5%={roi_5:+.4f} pero CI95_low={ci_low:+.4f}, "
            f"P(ROI>0|5%)={p_pos_5:.2f}, ROI_excl_top5={roi_excl_top5:+.4f}, "
            f"loo_market_negative={loo_negative} — señal no robusta."
        )

    secondary = "NEEDS_REALTIME_SHADOW" if not has_realtime_validation else None
    return {
        "primary": primary,
        "secondary": secondary,
        "reason": reason,
    }


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------


def run(
    db_path: str,
    out_dir: Path,
    start_date: str | None,
    end_date: str | None,
    min_edge: float = DEFAULT_MIN_EDGE,
    min_odds: float = DEFAULT_MIN_ODDS,
    max_odds: float = DEFAULT_MAX_ODDS,
) -> dict[str, Any]:
    if not out_dir.is_absolute():
        out_dir = Path.cwd() / out_dir
    allowed = (Path.cwd() / ALLOWED_OUT_DIR).resolve()
    if not str(out_dir.resolve()).startswith(str(allowed)):
        raise ValueError(
            f"out_dir debe estar bajo {ALLOWED_OUT_DIR}, recibido {out_dir}"
        )
    out_dir.mkdir(parents=True, exist_ok=True)

    opps, skips = detect_betfair(
        db_path, start_date, end_date, min_edge, min_odds, max_odds
    )

    baseline = _summary(opps, commission=0.0)
    with_2pct = _summary(opps, commission=0.02)
    with_5pct = _summary(opps, commission=0.05)
    with_65pct = _summary(opps, commission=0.065)

    threshold = _threshold_sweep(opps, commission=0.05)
    odds_buckets_gross = _by_odds_bucket(opps, commission=0.0)
    odds_buckets_5pct = _by_odds_bucket(opps, commission=0.05)
    edge_buckets_gross = _by_edge_bucket(opps, commission=0.0)
    edge_buckets_5pct = _by_edge_bucket(opps, commission=0.05)
    max_odds_caps = _max_odds_caps(opps, commission=0.05)
    concentration_5pct = _concentration(opps, commission=0.05)
    bootstrap_5pct = bootstrap_roi(opps, commission=0.05)
    bootstrap_gross = bootstrap_roi(opps, commission=0.0)
    loo_league = _leave_one_out(opps, lambda o: o.league_id, commission=0.05)
    loo_market = _leave_one_out(opps, lambda o: o.market_id, commission=0.05)
    loo_odds = _leave_one_out(
        opps, lambda o: replay._odds_bucket(o.offered_odds), commission=0.05
    )
    loo_edge = _leave_one_out(
        opps, lambda o: replay._edge_bucket(o.edge), commission=0.05
    )

    mapping = _mapping_sanity(opps)
    settle_sanity = _settlement_sanity(opps)

    decision = decide(
        baseline, with_5pct, bootstrap_5pct, concentration_5pct, loo_market, False
    )

    limitations = [
        "API-Football no está activa — sin scanner real-time disponible.",
        "odds_snapshots es upsert — no se puede medir duración real ni decay del edge.",
        "CLV 0% disponible para la ventana — no se prueba que la cuota offered sea pre-close real.",
        "Liquidez Betfair no validada — el feed actual no expone volumen disponible por selección.",
        "Sample chico (50–63 settled bets) — intervalos amplios incluso con bootstrap.",
        "1xBet sigue SHADOW_ONLY (feedback_1xbet_exchanges) — no se considera real-money candidate.",
        "Comisión Betfair en cuenta real puede variar 2–7% según rebate y país; se simulan 0/2/5/6.5%.",
        "Slippage real (cuota disponible al ejecutar) no se modela.",
    ]

    payload: dict[str, Any] = {
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "db_path": db_path,
        "params": {
            "start_date": start_date,
            "end_date": end_date,
            "min_edge": min_edge,
            "min_odds": min_odds,
            "max_odds": max_odds,
            "executable": {
                "source": BETFAIR_SOURCE,
                "bookmaker_id": BETFAIR_BOOKMAKER_ID,
            },
            "reference": {
                "source": REFERENCE_SOURCE[0],
                "bookmaker_id": REFERENCE_SOURCE[1],
            },
            "bootstrap_iterations": BOOTSTRAP_ITERATIONS,
            "bootstrap_seed": BOOTSTRAP_SEED,
        },
        "limitations": limitations,
        "skip_counts": skips,
        "baseline": baseline,
        "commission_scenarios": {
            "0%": baseline,
            "2%": with_2pct,
            "5%": with_5pct,
            "6.5%": with_65pct,
        },
        "threshold_sweep_5pct": threshold,
        "odds_buckets_gross": odds_buckets_gross,
        "odds_buckets_5pct": odds_buckets_5pct,
        "edge_buckets_gross": edge_buckets_gross,
        "edge_buckets_5pct": edge_buckets_5pct,
        "max_odds_caps_5pct": max_odds_caps,
        "concentration_5pct": concentration_5pct,
        "bootstrap_5pct": bootstrap_5pct,
        "bootstrap_gross": bootstrap_gross,
        "leave_one_out_league_5pct": loo_league,
        "leave_one_out_market_5pct": loo_market,
        "leave_one_out_odds_bucket_5pct": loo_odds,
        "leave_one_out_edge_bucket_5pct": loo_edge,
        "mapping_sanity": mapping,
        "settlement_sanity": settle_sanity,
        "decision": decision,
        "opportunities_sample": [asdict(o) for o in opps[:50]],
    }

    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    json_path = out_dir / f"opportunity_scanner_betfair_robustness_{ts}.json"
    md_path = out_dir / f"opportunity_scanner_betfair_robustness_{ts}.md"
    json_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False))
    md_path.write_text(_render_md(payload))
    return {"json": str(json_path), "md": str(md_path), "payload": payload}


# ---------------------------------------------------------------------------
# Markdown rendering
# ---------------------------------------------------------------------------


def _render_md(p: dict[str, Any]) -> str:
    lines: list[str] = []
    lines.append("# Opportunity Scanner — Betfair Robustness Audit\n")
    lines.append(f"- generated_at_utc: `{p['generated_at_utc']}`")
    lines.append(f"- db_path: `{p['db_path']}`")
    lines.append(f"- params: `{p['params']}`\n")

    b = p["baseline"]
    c5 = p["commission_scenarios"]["5%"]
    boot = p["bootstrap_5pct"]
    conc = p["concentration_5pct"]

    lines.append("## 1. Resumen ejecutivo\n")
    lines.append(
        f"- Betfair offline (baseline): n={b['opportunities_n']}, settled={b['settled_n']}, "
        f"win_rate={b['win_rate']:.4f}, ROI gross={b['roi_gross']:+.4f}"
    )
    lines.append(
        f"- ROI con 5% comisión: **{c5['roi_after_commission']:+.4f}** "
        f"(total {c5['total_pnl_after_commission']:+.4f} u)"
    )
    lines.append(
        f"- Bootstrap (5%): mean={boot['roi_mean']:+.4f} | "
        f"CI95=[{boot['ci95_low']:+.4f}, {boot['ci95_high']:+.4f}] | "
        f"P(ROI>0|5%)={boot['p_roi_positive_after_5pct_commission']:.4f}"
    )
    lines.append(
        f"- Concentración (5%): top5_share={conc.get('top5_share_of_total_pnl')}, "
        f"ROI excl top5 wins={conc.get('roi_excluding_top5_wins')}"
    )

    lines.append("\n## 2. Veredicto\n")
    lines.append(f"- primary: **{p['decision']['primary']}**")
    lines.append(f"- secondary: **{p['decision']['secondary']}**")
    lines.append(f"- reason: {p['decision']['reason']}")

    lines.append("\n## 3. Baseline Betfair offline\n")
    lines.append("```json")
    lines.append(json.dumps(b, indent=2))
    lines.append("```")

    lines.append("\n## 4. ROI con comisión\n")
    lines.append(
        "| commission | settled | win_rate | ROI gross | ROI after comm | total PnL | max DD | streak |"
    )
    lines.append("|---|---:|---:|---:|---:|---:|---:|---:|")
    for label, s in p["commission_scenarios"].items():
        lines.append(
            f"| {label} | {s['settled_n']} | {s['win_rate']:.4f} | {s['roi_gross']:+.4f} | "
            f"{s['roi_after_commission']:+.4f} | {s['total_pnl_after_commission']:+.4f} | "
            f"{s['max_drawdown_unit']:.4f} | {s['longest_losing_streak']} |"
        )

    def _table(title: str, key: str, rowkey: str) -> None:
        lines.append(f"\n## {title}\n")
        lines.append(
            f"| {rowkey} | n | settled | win_rate | ROI gross | ROI after 5% | max DD | streak |"
        )
        lines.append("|---|---:|---:|---:|---:|---:|---:|---:|")
        for r in p[key]:
            label = r.get(rowkey)
            lines.append(
                f"| {label} | {r['opportunities_n']} | {r['settled_n']} | {r['win_rate']:.4f} | "
                f"{r['roi_gross']:+.4f} | {r['roi_after_commission']:+.4f} | "
                f"{r['max_drawdown_unit']:.4f} | {r['longest_losing_streak']} |"
            )

    _table("5. Threshold sweep (5% commission)", "threshold_sweep_5pct", "min_edge")

    lines.append("\n## 6. Odds buckets (gross)\n")
    lines.append("| bucket | n | settled | ROI gross | ROI 5% |")
    lines.append("|---|---:|---:|---:|---:|")
    for g, c in zip(p["odds_buckets_gross"], p["odds_buckets_5pct"]):
        lines.append(
            f"| {g['bucket']} | {g['opportunities_n']} | {g['settled_n']} | "
            f"{g['roi_gross']:+.4f} | {c['roi_after_commission']:+.4f} |"
        )
    _table("6b. Max odds caps (5%)", "max_odds_caps_5pct", "max_odds")

    lines.append("\n## 7. Edge buckets\n")
    lines.append("| bucket | range | n | settled | win_rate | ROI gross | ROI 5% |")
    lines.append("|---|---|---:|---:|---:|---:|---:|")
    for g, c in zip(p["edge_buckets_gross"], p["edge_buckets_5pct"]):
        lines.append(
            f"| {g['bucket']} | {g['range']} | {g['opportunities_n']} | {g['settled_n']} | "
            f"{g['win_rate']:.4f} | {g['roi_gross']:+.4f} | {c['roi_after_commission']:+.4f} |"
        )

    lines.append("\n## 8. Concentration (5% commission)\n")
    lines.append("```json")
    lines.append(json.dumps(conc, indent=2))
    lines.append("```")

    lines.append("\n## 9. Bootstrap\n")
    lines.append("### 5% commission\n")
    lines.append("```json")
    lines.append(json.dumps(boot, indent=2))
    lines.append("```")
    lines.append("\n### Gross (0%)\n")
    lines.append("```json")
    lines.append(json.dumps(p["bootstrap_gross"], indent=2))
    lines.append("```")

    def _loo_table(title: str, key: str) -> None:
        lines.append(f"\n## {title}\n")
        lines.append("| excluded | n | settled | ROI 5% | max DD |")
        lines.append("|---|---:|---:|---:|---:|")
        for r in p[key]:
            lines.append(
                f"| {r['excluded']} | {r['opportunities_n']} | {r['settled_n']} | "
                f"{r['roi_after_commission']:+.4f} | {r['max_drawdown_unit']:.4f} |"
            )

    _loo_table("10. Leave-one-out by league (5%)", "leave_one_out_league_5pct")
    _loo_table("10b. Leave-one-out by market (5%)", "leave_one_out_market_5pct")
    _loo_table(
        "10c. Leave-one-out by odds bucket (5%)", "leave_one_out_odds_bucket_5pct"
    )
    _loo_table(
        "10d. Leave-one-out by edge bucket (5%)", "leave_one_out_edge_bucket_5pct"
    )

    lines.append("\n## 11. Mapping sanity\n")
    lines.append("```json")
    lines.append(json.dumps(p["mapping_sanity"], indent=2))
    lines.append("```")

    lines.append("\n## 12. Settlement sanity\n")
    lines.append("```json")
    lines.append(json.dumps(p["settlement_sanity"], indent=2))
    lines.append("```")

    lines.append("\n## 13. Limitaciones críticas\n")
    for lim in p["limitations"]:
        lines.append(f"- {lim}")

    lines.append("\n## 14. Recomendación\n")
    dec = p["decision"]
    if dec["primary"] == "BETFAIR_ROBUST_PROMISING":
        rec = (
            "Iniciar Opportunity Scanner real-time en modo SHADOW restringido a Betfair Exchange, "
            "M1/M5, ventana pre-match. Validar duración real del edge, slippage y liquidez en SHADOW "
            "durante 30–60 días o ≥200 settled bets antes de evaluar SEMI_AUTO."
        )
    elif dec["primary"] == "BETFAIR_WEAK_PROMISING":
        rec = (
            "NO subir a SEMI_AUTO. Implementar scanner real-time en SHADOW para validar la señal "
            "con CLV real, duración y liquidez. Requisitos antes de plantear SEMI_AUTO: "
            "(a) ≥200 settled bets, (b) ROI after 5% > 0 con CI95 lower > 0, "
            "(c) CLV mean > 0 sobre la nueva muestra, "
            "(d) ROI sobrevive a leave-one-market-out y leave-one-league-out, "
            "(e) ROI sin top-5 wins > 0, (f) liquidez Betfair verificada por feed."
        )
    else:
        rec = (
            "NO implementar nada todavía. La señal offline no sobrevive las pruebas mínimas. "
            "Antes de invertir en scanner real-time: reactivar API-Football, capturar CLV real, "
            "y rehacer el replay con más muestra."
        )
    lines.append(rec)

    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default="database/avenor.db")
    parser.add_argument("--out-dir", default="docs/audit_artifacts")
    parser.add_argument("--start-date", default="2026-04-01")
    parser.add_argument("--end-date", default=None)
    parser.add_argument("--min-edge", type=float, default=DEFAULT_MIN_EDGE)
    parser.add_argument("--min-odds", type=float, default=DEFAULT_MIN_ODDS)
    parser.add_argument("--max-odds", type=float, default=DEFAULT_MAX_ODDS)
    args = parser.parse_args(argv)
    result = run(
        args.db,
        Path(args.out_dir),
        args.start_date,
        args.end_date,
        args.min_edge,
        args.min_odds,
        args.max_odds,
    )
    print(f"Wrote {result['json']}")
    print(f"Wrote {result['md']}")
    dec = result["payload"]["decision"]
    print(f"Decision: primary={dec['primary']} secondary={dec['secondary']}")
    b = result["payload"]["baseline"]
    c5 = result["payload"]["commission_scenarios"]["5%"]
    print(
        f"baseline settled={b['settled_n']} roi_gross={b['roi_gross']:+.4f} "
        f"roi_after_5pct={c5['roi_after_commission']:+.4f}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
