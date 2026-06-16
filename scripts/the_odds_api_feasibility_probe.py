"""The Odds API — feasibility probe (Fase 6g).

Probe de bajo consumo de The Odds API (plan gratuito) para evaluar si puede
servir como proveedor externo inicial del nuevo Opportunity Scanner.

Una sola corrida. No hace loops, no hace polling, no es scanner realtime.
Cuesta ~5 créditos del plan gratuito de 500/mes (1 sports list + 2 sports * 1
region * 2 markets = 4 odds credits).

NUNCA imprime ni guarda el API key. NUNCA llama endpoints de apuestas (no
existen en The Odds API — es read-only por diseño). NUNCA modifica .env.
Sólo escribe reportes en ``docs/audit_artifacts/``.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:
    from dotenv import load_dotenv as _load_dotenv

    _load_dotenv(ROOT / ".env")
except Exception:
    pass

import httpx

ALLOWED_OUT_DIR = Path("docs/audit_artifacts")
BASE_URL = "https://api.the-odds-api.com/v4"

ENV_VAR_CANDIDATES = ("THE_ODDS_API_KEY", "ODDS_API_KEY", "THEODDS_API_KEY")

EXPECTED_SOCCER_KEYS = {
    "soccer_epl",
    "soccer_spain_la_liga",
    "soccer_italy_serie_a",
    "soccer_germany_bundesliga",
    "soccer_france_ligue_one",
    "soccer_netherlands_eredivisie",
    "soccer_portugal_primeira_liga",
    "soccer_brazil_campeonato",
    "soccer_turkey_super_lig",
}

USEFUL_BOOKMAKERS = {
    "pinnacle",
    "betfair",
    "betfair_ex_uk",
    "betfair_ex_eu",
    "bet365",
    "unibet",
    "unibet_eu",
    "bwin",
    "betway",
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _detect_api_key() -> tuple[str | None, str | None]:
    for name in ENV_VAR_CANDIDATES:
        v = os.getenv(name, "").strip()
        if v:
            return v, name
    return None, None


def _key_length_bucket(key: str | None) -> str:
    if not key:
        return "missing"
    if len(key) < 16:
        return "short"
    return "present"


def _sanitize(text: str, secrets: list[str]) -> str:
    out = str(text)
    for s in secrets:
        if s:
            out = out.replace(s, "***REDACTED***")
    return out


def _utcnow_str() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _extract_quota_headers(resp_headers: dict[str, str]) -> dict[str, Any]:
    headers_lower = {k.lower(): v for k, v in resp_headers.items()}

    def _int(k: str) -> int | None:
        v = headers_lower.get(k)
        try:
            return int(v) if v is not None else None
        except (TypeError, ValueError):
            return None

    return {
        "x_requests_remaining": _int("x-requests-remaining"),
        "x_requests_used": _int("x-requests-used"),
        "x_requests_last": _int("x-requests-last"),
    }


# ---------------------------------------------------------------------------
# API calls (read-only)
# ---------------------------------------------------------------------------


def fetch_sports(
    api_key: str, *, client: httpx.Client
) -> tuple[dict[str, Any], dict[str, Any]]:
    t0 = time.perf_counter()
    try:
        r = client.get(f"{BASE_URL}/sports", params={"apiKey": api_key})
    except Exception as exc:
        return {
            "error_class": type(exc).__name__,
            "ok": False,
            "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
        }, {}
    latency = round((time.perf_counter() - t0) * 1000, 1)
    body: list[Any] = []
    if r.status_code == 200:
        try:
            body = r.json()
        except Exception:
            body = []
    return {
        "status_code": r.status_code,
        "ok": r.status_code == 200,
        "latency_ms": latency,
        "items_n": len(body),
        "quota": _extract_quota_headers(dict(r.headers)),
    }, body


def fetch_odds(
    api_key: str,
    *,
    sport: str,
    regions: str,
    markets: str,
    bookmakers: str | None,
    client: httpx.Client,
) -> tuple[dict[str, Any], list[Any]]:
    params: dict[str, Any] = {
        "apiKey": api_key,
        "regions": regions,
        "markets": markets,
        "oddsFormat": "decimal",
        "dateFormat": "iso",
    }
    if bookmakers:
        params["bookmakers"] = bookmakers
    t0 = time.perf_counter()
    try:
        r = client.get(f"{BASE_URL}/sports/{sport}/odds", params=params)
    except Exception as exc:
        return {
            "sport": sport,
            "error_class": type(exc).__name__,
            "ok": False,
            "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
        }, []
    latency = round((time.perf_counter() - t0) * 1000, 1)
    body: list[Any] = []
    if r.status_code == 200:
        try:
            body = r.json()
        except Exception:
            body = []
    return {
        "sport": sport,
        "status_code": r.status_code,
        "ok": r.status_code == 200,
        "latency_ms": latency,
        "events_n": len(body),
        "quota": _extract_quota_headers(dict(r.headers)),
    }, body


# ---------------------------------------------------------------------------
# Analysis
# ---------------------------------------------------------------------------


def analyze_sports(sports: list[Any]) -> dict[str, Any]:
    soccer = [
        s
        for s in sports
        if str(s.get("group", "")).lower().startswith("soccer")
        or str(s.get("key", "")).startswith("soccer_")
    ]
    keys = sorted({s.get("key") for s in soccer if s.get("key")})
    found_expected = sorted(set(keys) & EXPECTED_SOCCER_KEYS)
    missing_expected = sorted(EXPECTED_SOCCER_KEYS - set(keys))
    return {
        "sports_total": len(sports),
        "soccer_sports": len(soccer),
        "soccer_keys": keys,
        "expected_found": found_expected,
        "expected_missing": missing_expected,
        "has_epl": "soccer_epl" in keys,
        "has_la_liga": "soccer_spain_la_liga" in keys,
        "has_serie_a": "soccer_italy_serie_a" in keys,
        "has_bundesliga": "soccer_germany_bundesliga" in keys,
        "has_ligue_one": "soccer_france_ligue_one" in keys,
        "has_eredivisie": "soccer_netherlands_eredivisie" in keys,
        "has_primeira_liga": "soccer_portugal_primeira_liga" in keys,
        "has_brazil": "soccer_brazil_campeonato" in keys,
        "has_super_lig": "soccer_turkey_super_lig" in keys,
    }


def analyze_odds_payload(sport: str, events: list[Any]) -> dict[str, Any]:
    bookmakers: set[str] = set()
    markets: set[str] = set()
    has_h2h = False
    has_totals = False
    has_totals_25 = False
    outcomes_counts: list[int] = []
    commence_times: list[str] = []
    bookmaker_last_updates_n = 0
    event_last_updates_n = 0
    h2h_outcomes_total = 0
    totals_outcomes_total = 0

    for ev in events:
        ct = ev.get("commence_time")
        if ct:
            commence_times.append(str(ct))
        # The Odds API does not put last_update on the event itself; track if present
        if ev.get("last_update") or ev.get("lastUpdate"):
            event_last_updates_n += 1
        for bm in ev.get("bookmakers", []) or []:
            key = bm.get("key") or bm.get("title")
            if key:
                bookmakers.add(str(key).lower())
            if bm.get("last_update"):
                bookmaker_last_updates_n += 1
            for m in bm.get("markets", []) or []:
                mkey = m.get("key")
                if not mkey:
                    continue
                markets.add(mkey)
                outs = m.get("outcomes", []) or []
                outcomes_counts.append(len(outs))
                if mkey == "h2h":
                    has_h2h = True
                    h2h_outcomes_total += len(outs)
                if mkey == "totals":
                    has_totals = True
                    totals_outcomes_total += len(outs)
                    if any(
                        abs(float(o.get("point", -999)) - 2.5) < 1e-9
                        for o in outs
                        if o.get("point") is not None
                    ):
                        has_totals_25 = True

    return {
        "sport": sport,
        "events_n": len(events),
        "commence_time_earliest": min(commence_times) if commence_times else None,
        "commence_time_latest": max(commence_times) if commence_times else None,
        "bookmakers_detected": sorted(bookmakers),
        "bookmakers_count": len(bookmakers),
        "useful_bookmakers_detected": sorted(bookmakers & USEFUL_BOOKMAKERS),
        "useful_bookmakers_count": len(bookmakers & USEFUL_BOOKMAKERS),
        "markets_detected": sorted(markets),
        "has_h2h": has_h2h,
        "has_totals": has_totals,
        "has_totals_2_5": has_totals_25,
        "h2h_outcomes_total": h2h_outcomes_total,
        "totals_outcomes_total": totals_outcomes_total,
        "outcomes_count_avg": (
            round(sum(outcomes_counts) / len(outcomes_counts), 2)
            if outcomes_counts
            else 0
        ),
        "bookmaker_last_update_rows": bookmaker_last_updates_n,
        "event_last_update_rows": event_last_updates_n,
    }


def _coverage_flags(by_sport: list[dict[str, Any]]) -> dict[str, Any]:
    bms: set[str] = set()
    has_h2h_any = False
    has_totals_25_any = False
    bm_last_update_total = 0
    for a in by_sport:
        bms.update(a.get("bookmakers_detected", []))
        if a.get("has_h2h"):
            has_h2h_any = True
        if a.get("has_totals_2_5"):
            has_totals_25_any = True
        bm_last_update_total += a.get("bookmaker_last_update_rows", 0)

    return {
        "bookmakers_union": sorted(bms),
        "supports_m1_h2h": has_h2h_any,
        "supports_m5_totals_2_5": has_totals_25_any,
        "supports_pinnacle": "pinnacle" in bms,
        "supports_betfair_exchange": any(
            b in bms for b in ("betfair", "betfair_ex_uk", "betfair_ex_eu")
        ),
        "supports_bet365": "bet365" in bms,
        "useful_bookmakers_in_feed": sorted(bms & USEFUL_BOOKMAKERS),
        "useful_bookmakers_n": len(bms & USEFUL_BOOKMAKERS),
        "can_build_reference_fair": ("pinnacle" in bms) and has_h2h_any,
        "can_compare_to_betfair_direct": any(
            b in bms for b in ("betfair", "betfair_ex_uk", "betfair_ex_eu")
        ),
        "can_measure_clv_later": "maybe — depende de timestamp/closing data; The Odds API no expone closing odds en endpoint snapshot",
        "has_tick_history": False,
        "timestamp_quality": _timestamp_quality(by_sport, bm_last_update_total),
    }


def _timestamp_quality(
    by_sport: list[dict[str, Any]], bm_last_update_total: int
) -> str:
    if not by_sport:
        return "no_data"
    bookmaker_rows = sum(
        len(a.get("bookmakers_detected", [])) * a.get("events_n", 0) for a in by_sport
    )
    if bookmaker_rows == 0:
        return "no_bookmakers"
    if bm_last_update_total >= bookmaker_rows * 0.5:
        return "per_bookmaker_update"
    if bm_last_update_total > 0:
        return "partial_per_bookmaker_update"
    return "missing"


def estimate_credit_costs(
    n_sports: int, n_regions: int, n_markets: int
) -> dict[str, Any]:
    cost_per_scan = n_sports * n_regions * n_markets
    return {
        "credits_per_full_scan": cost_per_scan,
        "credits_per_30s_loop_per_day": cost_per_scan * (86400 // 30),
        "credits_per_5min_loop_per_day": cost_per_scan * (86400 // 300),
        "credits_per_15min_loop_per_day": cost_per_scan * (86400 // 900),
        "credits_per_60min_loop_per_day": cost_per_scan * (86400 // 3600),
        "credits_per_60min_loop_per_month": cost_per_scan * (86400 // 3600) * 30,
        "free_tier_monthly_budget": 500,
    }


# ---------------------------------------------------------------------------
# Verdict
# ---------------------------------------------------------------------------


def decide(
    api_key: str | None,
    sports_call: dict[str, Any],
    coverage: dict[str, Any] | None,
    odds_calls: list[dict[str, Any]],
) -> dict[str, Any]:
    if not api_key:
        return {
            "verdict": "THE_ODDS_API_NOT_CONFIGURED",
            "reason": "Ninguna env var conocida (THE_ODDS_API_KEY/ODDS_API_KEY/THEODDS_API_KEY) está seteada.",
        }
    if not sports_call.get("ok"):
        sc = sports_call.get("status_code")
        if sc in (401, 403):
            return {
                "verdict": "THE_ODDS_API_AUTH_FAILED",
                "reason": f"Auth fallida (status={sc}).",
            }
        return {
            "verdict": "THE_ODDS_API_AUTH_FAILED",
            "reason": f"Sports endpoint falló (status={sc}, error_class={sports_call.get('error_class')}).",
        }
    if not coverage:
        return {
            "verdict": "THE_ODDS_API_NOT_ENOUGH",
            "reason": "No se pudo obtener odds; cobertura no determinable.",
        }
    useful_n = coverage.get("useful_bookmakers_n", 0)
    has_h2h = coverage.get("supports_m1_h2h", False)
    has_totals = coverage.get("supports_m5_totals_2_5", False)
    ts_quality = coverage.get("timestamp_quality")
    if not has_h2h or not has_totals:
        return {
            "verdict": "THE_ODDS_API_NOT_ENOUGH",
            "reason": f"Faltan markets necesarios (h2h={has_h2h}, totals_2_5={has_totals}).",
        }
    if useful_n < 2:
        return {
            "verdict": "THE_ODDS_API_NOT_ENOUGH",
            "reason": f"Sólo {useful_n} bookmaker(s) útiles detectados (mínimo 2).",
        }
    strong_timestamps = ts_quality == "per_bookmaker_update"
    pinnacle = coverage.get("supports_pinnacle", False)
    betfair = coverage.get("supports_betfair_exchange", False)
    if (
        useful_n >= 2
        and pinnacle
        and (betfair or coverage.get("supports_bet365"))
        and strong_timestamps
    ):
        return {
            "verdict": "THE_ODDS_API_FEASIBILITY_GO",
            "reason": (
                f"{useful_n} bookmakers útiles incluyendo Pinnacle "
                f"({'+ Betfair' if betfair else '+ Bet365'}), h2h+totals 2.5 OK, timestamps por bookmaker."
            ),
        }
    return {
        "verdict": "THE_ODDS_API_LIMITED_MVP",
        "reason": (
            f"useful_bookmakers={useful_n}, pinnacle={pinnacle}, betfair={betfair}, "
            f"bet365={coverage.get('supports_bet365')}, timestamps={ts_quality}. "
            "Suficiente para MVP limitado, no para producción competitiva."
        ),
    }


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------


def run(
    out_dir: Path,
    sports_arg: list[str],
    markets: str,
    regions: str,
    bookmakers_filter: str | None,
) -> dict[str, Any]:
    if not out_dir.is_absolute():
        out_dir = Path.cwd() / out_dir
    allowed = (Path.cwd() / ALLOWED_OUT_DIR).resolve()
    if not str(out_dir.resolve()).startswith(str(allowed)):
        raise ValueError(f"out_dir debe estar bajo {ALLOWED_OUT_DIR}")
    out_dir.mkdir(parents=True, exist_ok=True)

    api_key, key_env = _detect_api_key()
    secrets = [api_key] if api_key else []

    config_info = {
        "has_api_key": bool(api_key),
        "env_var_detected": key_env,
        "env_var_candidates_checked": list(ENV_VAR_CANDIDATES),
        "api_key_length_bucket": _key_length_bucket(api_key),
    }

    sports_call: dict[str, Any] = {"ok": False, "status_code": None}
    sports_payload: list[Any] = []
    sports_analysis: dict[str, Any] = {}
    odds_calls: list[dict[str, Any]] = []
    odds_analyses: list[dict[str, Any]] = []
    coverage: dict[str, Any] | None = None
    quota_history: list[dict[str, Any]] = []

    if api_key:
        try:
            with httpx.Client(timeout=20.0) as client:
                sports_call, sports_payload = fetch_sports(api_key, client=client)
                quota_history.append({"call": "sports", **sports_call.get("quota", {})})
                if sports_call.get("ok"):
                    sports_analysis = analyze_sports(sports_payload)
                    for sport in sports_arg:
                        call_meta, events = fetch_odds(
                            api_key,
                            sport=sport,
                            regions=regions,
                            markets=markets,
                            bookmakers=bookmakers_filter,
                            client=client,
                        )
                        odds_calls.append(call_meta)
                        quota_history.append(
                            {"call": f"odds:{sport}", **call_meta.get("quota", {})}
                        )
                        if call_meta.get("ok"):
                            odds_analyses.append(analyze_odds_payload(sport, events))
                    if odds_analyses:
                        coverage = _coverage_flags(odds_analyses)
        except Exception as exc:
            sports_call = {
                "ok": False,
                "error_class": type(exc).__name__,
                "sanitized_error": _sanitize(str(exc), secrets),
            }

    decision = decide(api_key, sports_call, coverage, odds_calls)

    n_sports = len(sports_arg)
    n_regions = len([r for r in regions.split(",") if r.strip()])
    n_markets = len([m for m in markets.split(",") if m.strip()])
    cost_est = estimate_credit_costs(n_sports, n_regions, n_markets)

    # Compute credits used during this probe
    credits_used = None
    credits_remaining = None
    quota_with_used = [q for q in quota_history if q.get("x_requests_used") is not None]
    quota_with_rem = [
        q for q in quota_history if q.get("x_requests_remaining") is not None
    ]
    if quota_with_used:
        first = quota_with_used[0]["x_requests_used"]
        last = quota_with_used[-1]["x_requests_used"]
        credits_used = max(0, (last or 0) - (first or 0))
    if quota_with_rem:
        credits_remaining = quota_with_rem[-1]["x_requests_remaining"]

    limitations = [
        "The Odds API plan gratuito: 500 credits/mes; este probe gasta ~5 credits (1 sports + 4 odds).",
        "No hay tick history en plan gratuito.",
        "No hay closing odds expuestas en endpoint snapshot — CLV no medible directo.",
        "No hay WebSocket en plan gratuito; sólo polling REST.",
        "Bookmakers disponibles dependen del plan y de la región; filtro por bookmaker key puede no reducir costo.",
        "Costo crece como sports × regions × markets — escalar con cuidado.",
        "API key NUNCA se loguea ni se reporta. Sólo se reporta env_var_name + length_bucket.",
        "Esta corrida es one-shot. No hay loop, ni scanner, ni persistencia en DB.",
    ]

    questions_for_opticodds = [
        "¿Incluyen Pinnacle, Betfair Exchange y Bet365 para fútbol europeo y sudamericano?",
        "¿Tienen streaming/WebSocket para odds updates en lugar de polling REST?",
        "¿Cada update incluye timestamp por bookmaker o sólo por evento?",
        "¿Tienen histórico de line movement (tick history) accesible?",
        "¿Tienen closing odds (post-kickoff) para medir CLV?",
        "¿Incluyen bet grading / settlement automático?",
        "¿Para Betfair Exchange entregan liquidity / available_to_back+lay sizes, o sólo precio?",
        "¿Cuál es la latencia promedio del feed (Pinnacle/Betfair) vs cuota real en pantalla?",
        "¿Cuál es el plan mínimo para soccer-only en las 9 ligas que cubrimos (PL, La Liga, Serie A, Bundesliga, Ligue 1, Eredivisie, Primeira Liga, Brasileirão, Süper Lig)?",
        "¿Pueden ofrecer trial de 7-14 días con acceso completo para validar?",
        "¿Hay rate limits por minuto/segundo en streaming o REST?",
        "¿Cubren M1 Match Winner y Over/Under 2.5 Goals para todas nuestras ligas?",
        "¿Soportan filtro server-side por bookmaker o por liga para reducir payload?",
        "¿Entregan event_id estable cross-bookmaker para hacer mapping con nuestro fixtures_results?",
        "¿Cuál es la política de uso para señales detectadas en su feed (atribución, restricciones comerciales)?",
    ]

    payload: dict[str, Any] = {
        "generated_at_utc": _utcnow_str(),
        "params": {
            "sports": sports_arg,
            "regions": regions,
            "markets": markets,
            "bookmakers_filter": bookmakers_filter,
        },
        "configuration": config_info,
        "sports_call": sports_call,
        "sports_analysis": sports_analysis,
        "odds_calls": odds_calls,
        "odds_analyses": odds_analyses,
        "coverage": coverage,
        "credit_usage": {
            "credits_used_this_probe": credits_used,
            "credits_remaining_after_probe": credits_remaining,
            "quota_history": quota_history,
        },
        "credit_cost_estimates": cost_est,
        "decision": decision,
        "limitations": limitations,
        "questions_for_opticodds": questions_for_opticodds,
    }

    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    json_path = out_dir / f"the_odds_api_feasibility_{ts}.json"
    md_path = out_dir / f"the_odds_api_feasibility_{ts}.md"
    json_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False))
    md_path.write_text(_render_md(payload))
    return {"json": str(json_path), "md": str(md_path), "payload": payload}


def _render_md(p: dict[str, Any]) -> str:
    lines: list[str] = []
    lines.append("# The Odds API — Feasibility Probe\n")
    lines.append(f"- generated_at_utc: `{p['generated_at_utc']}`")
    lines.append(f"- params: `{p['params']}`\n")

    dec = p["decision"]
    lines.append("## 1. Resumen ejecutivo\n")
    lines.append(f"- Verdict: **{dec['verdict']}**")
    lines.append(f"- Reason: {dec['reason']}")
    cu = p["credit_usage"]
    lines.append(
        f"- Credits usados (probe): {cu['credits_used_this_probe']} | "
        f"remaining después: {cu['credits_remaining_after_probe']}"
    )

    lines.append("\n## 2. Veredicto\n")
    lines.append(f"**{dec['verdict']}** — {dec['reason']}")

    lines.append("\n## 3. Configuración (sin secretos)\n")
    lines.append("```json")
    lines.append(json.dumps(p["configuration"], indent=2))
    lines.append("```")

    lines.append("\n## 4. Soccer sports detectados\n")
    if p["sports_analysis"]:
        lines.append("```json")
        lines.append(json.dumps(p["sports_analysis"], indent=2))
        lines.append("```")
    else:
        lines.append("(no data — sports endpoint failed or no key)")

    lines.append("\n## 5. Odds sample summary\n")
    for a in p["odds_analyses"]:
        lines.append(f"### `{a['sport']}`\n")
        lines.append("```json")
        lines.append(json.dumps(a, indent=2))
        lines.append("```\n")
    if not p["odds_analyses"]:
        lines.append("(no odds payload — calls failed or no key)")

    lines.append("\n## 6. Bookmakers detectados (union)\n")
    if p["coverage"]:
        lines.append(f"- todos: `{p['coverage']['bookmakers_union']}`")
        lines.append(
            f"- útiles: `{p['coverage']['useful_bookmakers_in_feed']}` (n={p['coverage']['useful_bookmakers_n']})"
        )
        lines.append(f"- Pinnacle: **{p['coverage']['supports_pinnacle']}**")
        lines.append(
            f"- Betfair Exchange: **{p['coverage']['supports_betfair_exchange']}**"
        )
        lines.append(f"- Bet365: **{p['coverage']['supports_bet365']}**")

    lines.append("\n## 7. Markets detectados\n")
    if p["coverage"]:
        lines.append(f"- supports_m1_h2h: **{p['coverage']['supports_m1_h2h']}**")
        lines.append(
            f"- supports_m5_totals_2_5: **{p['coverage']['supports_m5_totals_2_5']}**"
        )
        lines.append(
            f"- can_build_reference_fair: **{p['coverage']['can_build_reference_fair']}**"
        )
        lines.append(
            f"- can_compare_to_betfair_direct: **{p['coverage']['can_compare_to_betfair_direct']}**"
        )
        lines.append(
            f"- can_measure_clv_later: {p['coverage']['can_measure_clv_later']}"
        )
        lines.append(f"- has_tick_history: **{p['coverage']['has_tick_history']}**")

    lines.append("\n## 8. Timestamp / last_update quality\n")
    if p["coverage"]:
        lines.append(f"- timestamp_quality: **{p['coverage']['timestamp_quality']}**")

    lines.append("\n## 9. Credit usage\n")
    lines.append("```json")
    lines.append(json.dumps(p["credit_usage"], indent=2))
    lines.append("```")

    lines.append("\n## 10. Estimación de consumo mensual\n")
    lines.append("```json")
    lines.append(json.dumps(p["credit_cost_estimates"], indent=2))
    lines.append("```")

    lines.append("\n## 11. Gaps vs lo que necesitamos\n")
    lines.append(
        "- No expone closing odds → CLV difícil de medir sin persistencia propia."
    )
    lines.append("- No expone tick history en plan gratuito.")
    lines.append("- No expone Betfair liquidity (back/lay sizes) por API; sólo price.")
    lines.append("- Sólo polling REST (sin WebSocket en plan gratuito).")
    lines.append(
        "- Bookmaker coverage depende del plan; verificar Pinnacle/Betfair/Bet365 en plan elegido."
    )
    lines.append("- Sin event_id estable cross-bookmaker explícitamente documentado.")

    lines.append("\n## 12. Preguntas concretas para OpticOdds\n")
    for q in p["questions_for_opticodds"]:
        lines.append(f"- {q}")

    lines.append("\n## 13. Recomendación siguiente\n")
    v = dec["verdict"]
    if v == "THE_ODDS_API_FEASIBILITY_GO":
        rec = (
            "The Odds API plan gratuito es suficiente para un MVP de Opportunity Scanner "
            "con referencia externa. NO sustituye OpticOdds para producción, pero sirve para "
            "validar pipeline antes de la reunión del miércoles 20-may. Mantener uso < 50 credits/día "
            "para no agotar plan gratuito."
        )
    elif v == "THE_ODDS_API_LIMITED_MVP":
        rec = (
            "Sirve sólo para MVP limitado. Faltan Pinnacle o Betfair o timestamps fuertes. "
            "Llegar a la reunión con OpticOdds con esta evidencia para evaluar plan superior. "
            "NO migrar producción a esta fuente."
        )
    elif v == "THE_ODDS_API_NOT_ENOUGH":
        rec = (
            "No alcanza para nuestro caso (faltan markets, bookmakers o cobertura). "
            "Depender de OpticOdds o de Betfair direct exclusivamente."
        )
    elif v == "THE_ODDS_API_AUTH_FAILED":
        rec = (
            "API key inválida o revocada. Verificar dashboard de The Odds API y regenerar. "
            "Reintentar probe."
        )
    else:
        rec = "Configurar ODDS_API_KEY/THE_ODDS_API_KEY antes de continuar."
    lines.append(rec)
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", default="docs/audit_artifacts")
    parser.add_argument(
        "--sports",
        default="soccer_epl,soccer_spain_la_liga",
        help="Comma-separated soccer keys to sample (default keeps cost low)",
    )
    parser.add_argument("--markets", default="h2h,totals")
    parser.add_argument("--regions", default="eu")
    parser.add_argument(
        "--bookmakers",
        default=None,
        help="Optional comma-separated bookmaker keys (server-side filter if supported by plan)",
    )
    args = parser.parse_args(argv)
    sports = [s.strip() for s in args.sports.split(",") if s.strip()]
    result = run(
        Path(args.out_dir),
        sports_arg=sports,
        markets=args.markets,
        regions=args.regions,
        bookmakers_filter=args.bookmakers,
    )
    print(f"Wrote {result['json']}")
    print(f"Wrote {result['md']}")
    print(f"Verdict: {result['payload']['decision']['verdict']}")
    cu = result["payload"]["credit_usage"]
    print(
        f"Credits used: {cu['credits_used_this_probe']} | "
        f"remaining: {cu['credits_remaining_after_probe']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
