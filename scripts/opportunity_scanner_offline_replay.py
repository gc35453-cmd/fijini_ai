"""Opportunity Scanner — OFFLINE REPLAY (Fase 6b).

Simula oportunidades que el nuevo Opportunity Scanner habría detectado usando
las odds ya guardadas en ``database/avenor.db``. NO valida slippage, ejecución,
duración real, ni odds frescas. Sólo evalúa si hay desvíos de precio entre la
referencia sharp (Pinnacle) y los bookmakers disponibles.

Sólo lectura. Cualquier intento de write a la DB falla. Sólo escribe en
``docs/audit_artifacts/``.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.devig import power_devig

ALLOWED_OUT_DIR = Path("docs/audit_artifacts")

REFERENCE_SOURCE_PRIMARY = ("api_football", 4)  # Pinnacle via api_football
REFERENCE_SOURCE_SECONDARY = ("betfair_exchange", 100)  # Betfair Exchange (secondary)

M1_SELECTIONS = ("home", "draw", "away")
M5_SELECTIONS = ("over", "under")
M5_LINE = 2.5

DEFAULT_MIN_EDGE = 0.04
DEFAULT_MIN_ODDS = 1.40
DEFAULT_MAX_ODDS = 8.00

UNSAFE_BOOKMAKERS = {11}  # 1xBet — SHADOW_ONLY


@dataclass
class Opportunity:
    fixture_id: int
    kickoff_utc: str | None
    league_id: int | None
    market_id: int
    market_key: str
    line: float | None
    selection_key: str
    reference_source: str
    reference_bookmaker_id: int
    executable_source: str
    executable_bookmaker_id: int
    executable_bookmaker_name: str | None
    fair_prob_reference: float
    fair_odds_reference: float
    offered_odds: float
    min_acceptable_odds: float
    edge: float
    closing_odds: float | None
    clv: float | None
    clv_status: str
    result: int | None
    roi_unit: float | None
    simulated_pnl_flat_1u: float | None
    sim_status: str


def _open_ro(db_path: str) -> sqlite3.Connection:
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


def _writes_blocked(con: sqlite3.Connection) -> bool:
    try:
        con.execute("CREATE TABLE __replay_writeprobe (x INTEGER)")
    except sqlite3.OperationalError:
        return True
    return False


def _settle_m1(
    selection: str, goals_home: int | None, goals_away: int | None
) -> int | None:
    if goals_home is None or goals_away is None:
        return None
    if goals_home > goals_away:
        winner = "home"
    elif goals_home < goals_away:
        winner = "away"
    else:
        winner = "draw"
    return 1 if selection == winner else 0


def _settle_m5(
    selection: str, line: float, goals_home: int | None, goals_away: int | None
) -> int | None:
    if goals_home is None or goals_away is None:
        return None
    total = goals_home + goals_away
    if total == line:
        return None  # push — treat as void / no settlement
    is_over = total > line
    if selection == "over":
        return 1 if is_over else 0
    if selection == "under":
        return 1 if not is_over else 0
    return None


def _roi_unit(result: int | None, offered_odds: float) -> float | None:
    if result is None:
        return None
    if result == 1:
        return offered_odds - 1.0
    return -1.0


def _edge_bucket(edge: float) -> str:
    if edge < 0.06:
        return "04_06"
    if edge < 0.10:
        return "06_10"
    if edge < 0.20:
        return "10_20"
    return "20_plus"


def _odds_bucket(odds: float) -> str:
    if odds < 1.80:
        return "1.40_1.80"
    if odds < 2.50:
        return "1.80_2.50"
    if odds < 4.00:
        return "2.50_4.00"
    return "4.00_8.00"


def _load_snapshots(
    con: sqlite3.Connection, start_date: str | None, end_date: str | None
) -> dict[tuple[int, int, float], dict[tuple[str, int, str], list[sqlite3.Row]]]:
    """Return ``snapshots[(fixture_id, market_id, line_key)][(source, bookmaker_id, selection_key)] = [rows]``.

    ``line_key`` is ``COALESCE(line, -999.0)`` so M1 (line NULL) and M5 lines coexist.
    """
    where = ["market_id IN (1,5)"]
    args: list[Any] = []
    if start_date:
        where.append("captured_at_utc >= ?")
        args.append(start_date)
    if end_date:
        where.append("captured_at_utc <= ?")
        args.append(end_date)
    where_sql = " AND ".join(where)
    rows = con.execute(
        f"""
        SELECT fixture_id, market_id, market_key, line, selection_key,
               bookmaker_id, bookmaker_name, source, odds, captured_at_utc, is_closing
          FROM odds_snapshots
         WHERE {where_sql}
        """,
        args,
    ).fetchall()

    out: dict[tuple[int, int, float], dict[tuple[str, int, str], list[sqlite3.Row]]] = (
        defaultdict(lambda: defaultdict(list))
    )
    for r in rows:
        line_key = float(r["line"]) if r["line"] is not None else -999.0
        if r["market_id"] == 5 and abs(line_key - M5_LINE) > 1e-9:
            continue  # M5 scope is line=2.5 only
        out[(r["fixture_id"], r["market_id"], line_key)][
            (r["source"], r["bookmaker_id"], r["selection_key"])
        ].append(r)
    return out


def _load_fixtures(con: sqlite3.Connection) -> dict[int, sqlite3.Row]:
    rows = con.execute("""
        SELECT fixture_id, league_id, kickoff_utc, status, goals_home, goals_away
          FROM fixtures_results
        """).fetchall()
    return {r["fixture_id"]: r for r in rows}


def _reference_fair_probs(
    bucket: dict[tuple[str, int, str], list[sqlite3.Row]],
    market_id: int,
    ref_source: tuple[str, int],
) -> tuple[dict[str, float] | None, str | None]:
    selections = M1_SELECTIONS if market_id == 1 else M5_SELECTIONS
    raw: dict[str, float] = {}
    for sel in selections:
        rows = bucket.get((ref_source[0], ref_source[1], sel))
        if not rows:
            return None, f"missing reference selection {sel}"
        latest = max(rows, key=lambda r: r["captured_at_utc"] or "")
        odds = latest["odds"]
        if odds is None or odds <= 1.0:
            return None, f"invalid reference odds for {sel}: {odds}"
        raw[sel] = 1.0 / float(odds)
    fair = power_devig(raw)
    total = sum(fair.values())
    if abs(total - 1.0) > 1e-6:
        return None, f"devig sum {total:.6f} != 1"
    return fair, None


def _closing_odds_lookup(
    con: sqlite3.Connection,
) -> dict[tuple[int, int, str, float], float]:
    """Return closing odds keyed by (fixture, market, selection, line_key).

    Preference order: ``pinnacle_fdc_close`` → ``api_football`` with is_closing=1
    on the **reference bookmaker** (Pinnacle via api_football).
    """
    out: dict[tuple[int, int, str, float], float] = {}
    rows = con.execute("""
        SELECT fixture_id, market_id, selection_key, line, odds, source, bookmaker_id
          FROM odds_snapshots
         WHERE (source='pinnacle_fdc_close')
            OR (source='api_football' AND is_closing=1 AND bookmaker_id=4)
        """).fetchall()
    for r in rows:
        line_key = float(r["line"]) if r["line"] is not None else -999.0
        key = (r["fixture_id"], r["market_id"], r["selection_key"], line_key)
        if r["source"] == "pinnacle_fdc_close":
            out[key] = float(r["odds"])  # canonical close
        else:
            out.setdefault(key, float(r["odds"]))
    return out


def detect(
    db_path: str,
    start_date: str | None,
    end_date: str | None,
    min_edge: float,
    min_odds: float,
    max_odds: float,
) -> tuple[list[Opportunity], dict[str, int]]:
    con = _open_ro(db_path)
    if not _writes_blocked(con):
        raise RuntimeError("DB no abierta en read-only — abortando.")

    snapshots = _load_snapshots(con, start_date, end_date)
    fixtures = _load_fixtures(con)
    closes = _closing_odds_lookup(con)

    opportunities: list[Opportunity] = []
    skip_counts: dict[str, int] = defaultdict(int)

    for (fid, market_id, line_key), bucket in snapshots.items():
        line = None if line_key == -999.0 else line_key
        market_key = "match_1x2" if market_id == 1 else "ou_2_5"
        fx = fixtures.get(fid)

        ref_source = REFERENCE_SOURCE_PRIMARY
        fair, why = _reference_fair_probs(bucket, market_id, ref_source)
        if fair is None:
            skip_counts["SIM_SKIPPED_INCOMPLETE_REFERENCE"] += 1
            continue

        selections = M1_SELECTIONS if market_id == 1 else M5_SELECTIONS

        for (src, bid, sel), rows in bucket.items():
            if sel not in selections:
                continue
            if src == ref_source[0] and bid == ref_source[1]:
                continue  # no self-comparison
            latest = max(rows, key=lambda r: r["captured_at_utc"] or "")
            offered_odds = latest["odds"]
            if offered_odds is None or offered_odds <= 1.0:
                skip_counts["SIM_SKIPPED_INCOMPLETE_EXECUTABLE"] += 1
                continue
            if offered_odds < min_odds or offered_odds > max_odds:
                skip_counts["SIM_SKIPPED_ODDS_OUT_OF_RANGE"] += 1
                continue

            fp = fair[sel]
            if fp <= 0:
                continue
            edge = fp * float(offered_odds) - 1.0
            min_acceptable_odds = (1.0 + min_edge) / fp
            if edge < min_edge:
                skip_counts["SIM_SKIPPED_EDGE_BELOW_THRESHOLD"] += 1
                continue

            # Settlement
            if market_id == 1:
                result = _settle_m1(
                    sel,
                    fx["goals_home"] if fx else None,
                    fx["goals_away"] if fx else None,
                )
            else:
                result = _settle_m5(
                    sel,
                    float(line) if line is not None else M5_LINE,
                    fx["goals_home"] if fx else None,
                    fx["goals_away"] if fx else None,
                )

            roi = _roi_unit(result, float(offered_odds))
            pnl = roi  # flat 1u stake → roi == pnl
            if result is None:
                sim_status = "SIM_NO_RESULT"
            elif result == 1:
                sim_status = "SIM_SETTLED_WIN"
            else:
                sim_status = "SIM_SETTLED_LOSS"

            close_key = (fid, market_id, sel, line_key)
            close_odds = closes.get(close_key)
            if close_odds is not None and close_odds > 1.0:
                clv = (float(offered_odds) / close_odds) - 1.0
                clv_status = "AVAILABLE"
            else:
                clv = None
                clv_status = "UNAVAILABLE"

            opportunities.append(
                Opportunity(
                    fixture_id=fid,
                    kickoff_utc=fx["kickoff_utc"] if fx else None,
                    league_id=fx["league_id"] if fx else None,
                    market_id=market_id,
                    market_key=market_key,
                    line=line,
                    selection_key=sel,
                    reference_source=ref_source[0],
                    reference_bookmaker_id=ref_source[1],
                    executable_source=src,
                    executable_bookmaker_id=bid,
                    executable_bookmaker_name=latest["bookmaker_name"],
                    fair_prob_reference=fp,
                    fair_odds_reference=1.0 / fp,
                    offered_odds=float(offered_odds),
                    min_acceptable_odds=min_acceptable_odds,
                    edge=edge,
                    closing_odds=close_odds,
                    clv=clv,
                    clv_status=clv_status,
                    result=result,
                    roi_unit=roi,
                    simulated_pnl_flat_1u=pnl,
                    sim_status=sim_status,
                )
            )

    return opportunities, dict(skip_counts)


def _max_drawdown(pnl_series: list[float]) -> float:
    cum = 0.0
    peak = 0.0
    max_dd = 0.0
    for p in pnl_series:
        cum += p
        if cum > peak:
            peak = cum
        dd = peak - cum
        if dd > max_dd:
            max_dd = dd
    return max_dd


def _longest_losing_streak(results: list[int]) -> int:
    longest = 0
    cur = 0
    for r in results:
        if r == 0:
            cur += 1
            if cur > longest:
                longest = cur
        else:
            cur = 0
    return longest


def _summary(opps: list[Opportunity]) -> dict[str, Any]:
    settled = [o for o in opps if o.result is not None]
    wins = [o for o in settled if o.result == 1]
    clv_avail = [o for o in settled if o.clv is not None]
    if settled:
        ordered = sorted(settled, key=lambda o: (o.kickoff_utc or "", o.fixture_id))
        pnl_series = [o.simulated_pnl_flat_1u or 0.0 for o in ordered]
        result_series = [o.result for o in ordered if o.result is not None]
        roi = sum(pnl_series) / len(settled)
        win_rate = len(wins) / len(settled)
        max_dd = _max_drawdown(pnl_series)
        lose_streak = _longest_losing_streak(result_series)
    else:
        pnl_series = []
        roi = 0.0
        win_rate = 0.0
        max_dd = 0.0
        lose_streak = 0

    def _median(xs: list[float]) -> float:
        if not xs:
            return 0.0
        s = sorted(xs)
        mid = len(s) // 2
        if len(s) % 2:
            return s[mid]
        return (s[mid - 1] + s[mid]) / 2.0

    edges = [o.edge for o in opps]
    odds = [o.offered_odds for o in opps]
    return {
        "opportunities_n": len(opps),
        "settled_n": len(settled),
        "wins_n": len(wins),
        "no_result_n": len(opps) - len(settled),
        "win_rate": round(win_rate, 4),
        "roi_flat_1u": round(roi, 4),
        "total_pnl_flat_1u": round(sum(pnl_series), 4),
        "avg_edge": round(sum(edges) / len(edges), 4) if edges else 0.0,
        "median_edge": round(_median(edges), 4),
        "avg_offered_odds": round(sum(odds) / len(odds), 4) if odds else 0.0,
        "avg_fair_odds": (
            round(sum(o.fair_odds_reference for o in opps) / len(opps), 4)
            if opps
            else 0.0
        ),
        "clv_available_n": len(clv_avail),
        "clv_available_rate": (
            round(len(clv_avail) / len(settled), 4) if settled else 0.0
        ),
        "avg_clv": (
            round(sum(o.clv for o in clv_avail) / len(clv_avail), 4)
            if clv_avail
            else None
        ),
        "beat_close_rate": (
            round(sum(1 for o in clv_avail if (o.clv or 0) > 0) / len(clv_avail), 4)
            if clv_avail
            else None
        ),
        "max_drawdown_unit": round(max_dd, 4),
        "longest_losing_streak": lose_streak,
    }


def _breakdown(opps: list[Opportunity], key_fn, label_fn=str) -> list[dict[str, Any]]:
    groups: dict[Any, list[Opportunity]] = defaultdict(list)
    for o in opps:
        groups[key_fn(o)].append(o)
    out = []
    for key, group in groups.items():
        s = _summary(group)
        s["key"] = label_fn(key)
        out.append(s)
    out.sort(key=lambda d: (-(d["settled_n"]), d["key"]))
    return out


def _candidate_segments(
    bookmaker_breakdown: list[dict[str, Any]],
    market_breakdown: list[dict[str, Any]],
    league_breakdown: list[dict[str, Any]],
    market_x_league: list[dict[str, Any]],
    min_edge: float,
) -> list[dict[str, Any]]:
    segments: list[dict[str, Any]] = []

    def _classify(row: dict[str, Any], scope: str) -> dict[str, Any]:
        settled = row["settled_n"]
        roi = row["roi_flat_1u"]
        avg_edge = row["avg_edge"]
        clv = row.get("avg_clv")
        if (
            settled >= 50
            and roi > 0
            and avg_edge > min_edge
            and (clv is None or clv >= 0)
        ):
            tag = "PROMISING_SHADOW_SEGMENT"
        elif settled >= 20 and roi > 0:
            tag = "WEAK_SEGMENT"
        else:
            tag = "NO_SIGNAL"
        return {"scope": scope, "key": row["key"], **row, "segment_tag": tag}

    for r in bookmaker_breakdown:
        segments.append(_classify(r, "bookmaker"))
    for r in market_breakdown:
        segments.append(_classify(r, "market"))
    for r in league_breakdown:
        segments.append(_classify(r, "league"))
    for r in market_x_league:
        segments.append(_classify(r, "market_x_league"))
    return segments


def _decision(
    global_summary: dict[str, Any], candidate_segments: list[dict[str, Any]]
) -> dict[str, Any]:
    promising = [
        s for s in candidate_segments if s["segment_tag"] == "PROMISING_SHADOW_SEGMENT"
    ]
    weak = [s for s in candidate_segments if s["segment_tag"] == "WEAK_SEGMENT"]
    settled = global_summary["settled_n"]

    if settled == 0:
        return {
            "decision": "NEEDS_REALTIME_ODDS",
            "reason": "No hay opportunities con resultados — datos insuficientes para evaluar señal.",
        }
    if promising:
        return {
            "decision": "OFFLINE_REPLAY_PROMISING",
            "reason": (
                f"{len(promising)} segmentos con sample >=50, ROI>0 y edge>min. "
                f"Global ROI {global_summary['roi_flat_1u']:+.4f} en {settled} settled bets."
            ),
        }
    if weak and global_summary["roi_flat_1u"] > 0:
        return {
            "decision": "OFFLINE_REPLAY_WEAK",
            "reason": (
                f"Sin segmentos PROMISING pero {len(weak)} WEAK con ROI>0 "
                f"(global ROI {global_summary['roi_flat_1u']:+.4f}, n={settled}). "
                "Muestra insuficiente para conclusiones firmes."
            ),
        }
    return {
        "decision": "OFFLINE_REPLAY_NO_SIGNAL",
        "reason": (
            f"Global ROI {global_summary['roi_flat_1u']:+.4f} en {settled} settled bets, "
            "sin segmentos promising/weak."
        ),
    }


def run(
    db_path: str,
    out_dir: Path,
    start_date: str | None,
    end_date: str | None,
    min_edge: float,
    min_odds: float,
    max_odds: float,
) -> dict[str, Any]:
    if not out_dir.is_absolute():
        out_dir = Path.cwd() / out_dir
    allowed = (Path.cwd() / ALLOWED_OUT_DIR).resolve()
    if not str(out_dir.resolve()).startswith(str(allowed)):
        raise ValueError(
            f"out_dir debe estar bajo {ALLOWED_OUT_DIR}, recibido {out_dir}"
        )
    out_dir.mkdir(parents=True, exist_ok=True)

    opps, skip_counts = detect(
        db_path, start_date, end_date, min_edge, min_odds, max_odds
    )

    bm_breakdown = _breakdown(
        opps,
        lambda o: f"{o.executable_bookmaker_name or o.executable_bookmaker_id} [{o.executable_source}]",
    )
    market_breakdown = _breakdown(opps, lambda o: f"M{o.market_id}_{o.market_key}")
    league_breakdown = _breakdown(opps, lambda o: f"league_{o.league_id}")
    mxl_breakdown = _breakdown(
        opps,
        lambda o: f"M{o.market_id}|L{o.league_id}",
    )
    edge_breakdown = _breakdown(opps, lambda o: _edge_bucket(o.edge))
    odds_breakdown = _breakdown(opps, lambda o: _odds_bucket(o.offered_odds))

    global_summary = _summary(opps)
    candidate_segments = _candidate_segments(
        bm_breakdown, market_breakdown, league_breakdown, mxl_breakdown, min_edge
    )
    decision = _decision(global_summary, candidate_segments)

    limitations = [
        "API-Football subscription/API key NO está activa actualmente — no hay scanner real-time disponible.",
        "odds_snapshots es upsert: 1 fila por (fixture,market,selection,line,bookmaker,source). No hay tick-by-tick.",
        "No se puede validar duración real de una oportunidad ni cuánto persistió el edge.",
        "No se puede medir slippage real entre detected_odds y executed_odds.",
        "No se puede validar confirmability manual ni latencia humana.",
        "No se conocen los límites de stake/restricciones por bookmaker.",
        "1xBet está marcado SHADOW_ONLY (feedback_1xbet_exchanges); no es candidato para dinero real.",
        "Liquidez Betfair Exchange no se valida — el feed actual no expone volumen disponible por selección.",
        "Closing odds: pinnacle_fdc_close es histórico (2020), no cruza con fixtures recientes. "
        "api_football is_closing=1 sólo cubre puñado de fixtures recientes ⇒ CLV mayormente UNAVAILABLE.",
        "Reference Pinnacle vía api_football puede no reflejar el momento de máxima eficiencia; "
        "el verdadero close sharp no está capturado.",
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
            "reference_primary": list(REFERENCE_SOURCE_PRIMARY),
            "reference_secondary": list(REFERENCE_SOURCE_SECONDARY),
            "m5_line_scope": M5_LINE,
        },
        "limitations": limitations,
        "skip_counts": skip_counts,
        "global": global_summary,
        "breakdowns": {
            "by_executable_bookmaker": bm_breakdown,
            "by_market": market_breakdown,
            "by_league": league_breakdown,
            "by_market_x_league": mxl_breakdown,
            "by_edge_bucket": edge_breakdown,
            "by_odds_bucket": odds_breakdown,
        },
        "candidate_segments": candidate_segments,
        "decision": decision,
        "recommended_next_step": _recommended_next_step(decision),
        "opportunities_sample": [asdict(o) for o in opps[:50]],
    }

    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    json_path = out_dir / f"opportunity_scanner_offline_replay_{ts}.json"
    md_path = out_dir / f"opportunity_scanner_offline_replay_{ts}.md"
    json_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False))
    md_path.write_text(_render_md(payload))
    return {"json": str(json_path), "md": str(md_path), "payload": payload}


def _recommended_next_step(decision: dict[str, Any]) -> str:
    dec = decision["decision"]
    if dec == "OFFLINE_REPLAY_PROMISING":
        return (
            "Reactivar feed odds (API-Football u otro proveedor) e implementar scanner real-time "
            "en SHADOW para validar duración/slippage en los segmentos PROMISING."
        )
    if dec == "OFFLINE_REPLAY_WEAK":
        return (
            "Ampliar ventana de datos / esperar más sample. No subir a SEMI_AUTO. "
            "Considerar integrar proveedor odds adicional para diversificar executable bookmakers."
        )
    if dec == "OFFLINE_REPLAY_NO_SIGNAL":
        return (
            "No hay señal en los bookmakers disponibles. "
            "Investigar Betfair Exchange (liquidez) o integrar nuevo proveedor de odds antes de implementar nada."
        )
    if dec == "NEEDS_REALTIME_ODDS":
        return (
            "Reactivar API-Football u otro feed antes de cualquier nuevo replay. "
            "Sin datos no se puede decidir."
        )
    return "Investigar fuente de odds y mapping antes de seguir."


def _render_md(p: dict[str, Any]) -> str:
    lines: list[str] = []
    lines.append("# Opportunity Scanner — Offline Replay\n")
    lines.append(f"- generated_at_utc: `{p['generated_at_utc']}`")
    lines.append(f"- db_path: `{p['db_path']}`")
    lines.append(f"- params: `{p['params']}`\n")

    lines.append("## 1. Executive summary\n")
    g = p["global"]
    lines.append(
        f"- Decision: **{p['decision']['decision']}** — {p['decision']['reason']}"
    )
    lines.append(f"- Recommended next step: {p['recommended_next_step']}")
    lines.append(
        f"- Opportunities detected: {g['opportunities_n']} | settled: {g['settled_n']} | "
        f"wins: {g['wins_n']} | win_rate: {g['win_rate']}"
    )
    lines.append(
        f"- ROI flat 1u: **{g['roi_flat_1u']:+.4f}** | total PnL 1u: {g['total_pnl_flat_1u']:+.4f}"
    )
    lines.append(
        f"- avg_edge: {g['avg_edge']:.4f} | median_edge: {g['median_edge']:.4f} | "
        f"avg_offered_odds: {g['avg_offered_odds']:.4f}"
    )
    lines.append(
        f"- max_drawdown_unit: {g['max_drawdown_unit']:.4f} | longest_losing_streak: {g['longest_losing_streak']}"
    )
    lines.append(
        f"- CLV available: {g['clv_available_n']} ({g['clv_available_rate']*100:.1f}% of settled) | "
        f"avg_clv: {g['avg_clv']} | beat_close_rate: {g['beat_close_rate']}"
    )

    lines.append("\n## 2. Data sources and limitations\n")
    for lim in p["limitations"]:
        lines.append(f"- {lim}")
    lines.append("\n### Skip counts\n")
    for k, v in p["skip_counts"].items():
        lines.append(f"- `{k}`: {v}")

    lines.append("\n## 3. Reference/executable coverage\n")
    lines.append(
        f"- Reference primary: `{p['params']['reference_primary']}` (Pinnacle via api_football, devig power)"
    )
    lines.append(
        f"- Reference secondary: `{p['params']['reference_secondary']}` (Betfair Exchange, not used as primary)"
    )

    lines.append("\n## 4. Global metrics\n")
    lines.append("```json")
    lines.append(json.dumps(g, indent=2))
    lines.append("```")

    def _table(name: str, rows: list[dict[str, Any]]) -> None:
        lines.append(f"\n## {name}\n")
        lines.append(
            "| key | n | settled | wins | win_rate | ROI 1u | total PnL | avg_edge | avg_odds | clv_n | beat_close | max_dd | streak |"
        )
        lines.append(
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"
        )
        for r in rows:
            lines.append(
                f"| {r['key']} | {r['opportunities_n']} | {r['settled_n']} | {r['wins_n']} | "
                f"{r['win_rate']:.3f} | {r['roi_flat_1u']:+.4f} | {r['total_pnl_flat_1u']:+.4f} | "
                f"{r['avg_edge']:.4f} | {r['avg_offered_odds']:.3f} | {r['clv_available_n']} | "
                f"{r['beat_close_rate']} | {r['max_drawdown_unit']:.3f} | {r['longest_losing_streak']} |"
            )

    _table(
        "5. By executable bookmaker/source", p["breakdowns"]["by_executable_bookmaker"]
    )
    _table("6. By market", p["breakdowns"]["by_market"])
    _table("6b. By league", p["breakdowns"]["by_league"])
    _table("6c. By market × league", p["breakdowns"]["by_market_x_league"])
    _table("7. By edge bucket", p["breakdowns"]["by_edge_bucket"])
    _table("7b. By odds bucket", p["breakdowns"]["by_odds_bucket"])

    lines.append("\n## 8. Candidate segments\n")
    promising = [
        s
        for s in p["candidate_segments"]
        if s["segment_tag"] == "PROMISING_SHADOW_SEGMENT"
    ]
    weak = [s for s in p["candidate_segments"] if s["segment_tag"] == "WEAK_SEGMENT"]
    lines.append(
        f"- PROMISING: {len(promising)} | WEAK: {len(weak)} | NO_SIGNAL: {len(p['candidate_segments']) - len(promising) - len(weak)}\n"
    )
    if promising:
        lines.append("### Promising\n")
        lines.append("| scope | key | settled | ROI 1u | avg_edge | avg_clv |")
        lines.append("|---|---|---:|---:|---:|---:|")
        for s in promising:
            lines.append(
                f"| {s['scope']} | {s['key']} | {s['settled_n']} | {s['roi_flat_1u']:+.4f} | "
                f"{s['avg_edge']:.4f} | {s['avg_clv']} |"
            )
    if weak:
        lines.append("\n### Weak\n")
        lines.append("| scope | key | settled | ROI 1u | avg_edge | avg_clv |")
        lines.append("|---|---|---:|---:|---:|---:|")
        for s in weak:
            lines.append(
                f"| {s['scope']} | {s['key']} | {s['settled_n']} | {s['roi_flat_1u']:+.4f} | "
                f"{s['avg_edge']:.4f} | {s['avg_clv']} |"
            )

    lines.append("\n## 9. CLV availability\n")
    lines.append(
        f"- Settled bets with closing odds: {g['clv_available_n']}/{g['settled_n']} "
        f"({g['clv_available_rate']*100:.1f}%)"
    )
    lines.append(f"- avg_clv: {g['avg_clv']} | beat_close_rate: {g['beat_close_rate']}")
    lines.append(
        "- Closing sources used: pinnacle_fdc_close (histórico) + api_football is_closing=1 (escaso para fixtures recientes)."
    )

    lines.append("\n## 10. Risk / drawdown\n")
    lines.append(
        f"- max_drawdown_unit (1u flat, ordered by kickoff): {g['max_drawdown_unit']}"
    )
    lines.append(f"- longest_losing_streak: {g['longest_losing_streak']}")

    lines.append("\n## 11. Decision\n")
    lines.append(f"**{p['decision']['decision']}** — {p['decision']['reason']}")

    lines.append("\n## 12. Recommended next step\n")
    lines.append(p["recommended_next_step"])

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
    out_dir = Path(args.out_dir)
    result = run(
        args.db,
        out_dir,
        args.start_date,
        args.end_date,
        args.min_edge,
        args.min_odds,
        args.max_odds,
    )
    print(f"Wrote {result['json']}")
    print(f"Wrote {result['md']}")
    print(f"Decision: {result['payload']['decision']['decision']}")
    g = result["payload"]["global"]
    print(
        f"opportunities_n={g['opportunities_n']} settled_n={g['settled_n']} "
        f"win_rate={g['win_rate']} roi_flat_1u={g['roi_flat_1u']:+.4f}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
