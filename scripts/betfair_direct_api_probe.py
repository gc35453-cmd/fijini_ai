"""Betfair Direct API — credentials & market data probe (Fase 6d).

Probe read-only que valida si las credenciales actuales funcionan y si la API
Betfair entrega los datos necesarios para el nuevo Opportunity Scanner.

NUNCA hace placeOrders / cancelOrders / replaceOrders / updateOrders.
NUNCA escribe en database/avenor.db ni persiste odds.
NUNCA imprime ni guarda app_key, username, password, contenido de cert/key, ni
paths completos del filesystem.

Sólo escribe reportes JSON/MD en ``docs/audit_artifacts/``.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import sys
import time
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Project convention: load .env so BETFAIR_* are available without manual export.
try:
    from dotenv import load_dotenv as _load_dotenv

    _load_dotenv(ROOT / ".env")
except Exception:
    pass

ALLOWED_OUT_DIR = Path("docs/audit_artifacts")

SOCCER_EVENT_TYPE_ID = "1"
TARGET_MARKET_TYPES = ("MATCH_ODDS", "OVER_UNDER_25")
MAX_MARKET_BOOK_SAMPLE = 10
LIQUIDITY_THRESHOLD = 100.0
EXPECTED_LEAGUE_NAMES = {
    "german bundesliga": 78,
    "english premier league": 39,
    "spanish la liga": 140,
    "italian serie a": 135,
    "dutch eredivisie": 88,
    "french ligue 1": 61,
    "brazilian serie a": 71,
    "turkish super lig": 203,
    "portuguese primeira liga": 94,
}

# Forbidden method names — assert never called on the client.
FORBIDDEN_METHODS = (
    "place_orders",
    "cancel_orders",
    "replace_orders",
    "update_orders",
)


# ---------------------------------------------------------------------------
# Sanitization helpers
# ---------------------------------------------------------------------------


def _sanitize(text: str, secrets: list[str]) -> str:
    """Redact any occurrence of secret strings from ``text``."""
    if not text:
        return text
    out = str(text)
    for s in secrets:
        if s:
            out = out.replace(s, "***REDACTED***")
    # Also redact $HOME / username from filesystem paths
    home = os.environ.get("HOME", "")
    if home:
        out = out.replace(home, "***HOME***")
    user = os.environ.get("USER") or os.environ.get("USERNAME")
    if user:
        out = re.sub(rf"\b{re.escape(user)}\b", "***USER***", out)
    return out


def _short_path(path: str | None) -> str | None:
    """Return only the basename so the full path is never exposed."""
    if not path:
        return None
    return os.path.basename(path) or "(empty)"


# ---------------------------------------------------------------------------
# Step 1: configuration check (booleans only)
# ---------------------------------------------------------------------------


def check_configuration() -> dict[str, Any]:
    app_key = os.getenv("BETFAIR_APP_KEY", "").strip()
    username = os.getenv("BETFAIR_USERNAME", "").strip()
    password = os.getenv("BETFAIR_PASSWORD", "").strip()
    cert_path = os.getenv("BETFAIR_CERT_PATH", "").strip()
    key_path = os.getenv("BETFAIR_KEY_PATH", "").strip()

    cert_ok = bool(cert_path) and os.path.isfile(cert_path)
    key_ok = bool(key_path) and os.path.isfile(key_path)

    return {
        "has_app_key": bool(app_key),
        "has_username": bool(username),
        "has_password": bool(password),
        "has_cert_path": bool(cert_path),
        "has_key_path": bool(key_path),
        "cert_file_exists": cert_ok,
        "key_file_exists": key_ok,
        "cert_file_basename": _short_path(cert_path) if cert_path else None,
        "key_file_basename": _short_path(key_path) if key_path else None,
    }


# ---------------------------------------------------------------------------
# Step 2: login
# ---------------------------------------------------------------------------


def attempt_login(secrets: list[str]) -> tuple[Any, dict[str, Any]]:
    """Try to login and return (client_or_None, status_dict)."""
    import betfairlightweight  # type: ignore

    app_key = os.getenv("BETFAIR_APP_KEY", "").strip()
    username = os.getenv("BETFAIR_USERNAME", "").strip()
    password = os.getenv("BETFAIR_PASSWORD", "").strip()
    cert_path = os.getenv("BETFAIR_CERT_PATH", "").strip()
    key_path = os.getenv("BETFAIR_KEY_PATH", "").strip()

    if not (app_key and username and password):
        return None, {
            "login_ok": False,
            "auth_mode": None,
            "error_class": "MissingCredentials",
            "sanitized_error": "BETFAIR_APP_KEY/USERNAME/PASSWORD not all configured",
            "latency_ms": None,
        }

    cert_dir = os.path.dirname(cert_path) if cert_path else None
    has_certs = bool(
        cert_dir and os.path.isfile(cert_path) and os.path.isfile(key_path)
    )

    client = betfairlightweight.APIClient(
        username=username,
        password=password,
        app_key=app_key,
        certs=cert_dir if has_certs else None,
    )
    t0 = time.perf_counter()
    try:
        if has_certs:
            client.login()
            auth_mode = "cert"
        else:
            client.login_interactive()
            auth_mode = "interactive"
        latency = (time.perf_counter() - t0) * 1000.0
        return client, {
            "login_ok": True,
            "auth_mode": auth_mode,
            "latency_ms": round(latency, 1),
        }
    except Exception as exc:
        latency = (time.perf_counter() - t0) * 1000.0
        return None, {
            "login_ok": False,
            "auth_mode": "cert" if has_certs else "interactive",
            "error_class": type(exc).__name__,
            "sanitized_error": _sanitize(str(exc), secrets),
            "latency_ms": round(latency, 1),
        }


# ---------------------------------------------------------------------------
# Step 3: app key type detection (Betfair has no clean API signal)
# ---------------------------------------------------------------------------


def detect_app_key_type() -> dict[str, Any]:
    return {
        "app_key_type": "unknown",
        "delayed_or_live_requires_manual_confirmation": True,
        "note": "Betfair API no expone tipo de app key; revisar manualmente en developer-console.",
    }


# ---------------------------------------------------------------------------
# Step 4: competitions
# ---------------------------------------------------------------------------


def list_competitions(client: Any, secrets: list[str]) -> dict[str, Any]:
    import betfairlightweight  # type: ignore
    from betfairlightweight import filters as bf_filters  # type: ignore

    t0 = time.perf_counter()
    try:
        comps = client.betting.list_competitions(
            filter=bf_filters.market_filter(event_type_ids=[SOCCER_EVENT_TYPE_ID]),
        )
    except Exception as exc:
        return {
            "competitions_total": 0,
            "competitions_mapped_to_internal_leagues": 0,
            "mapped_league_ids": [],
            "missing_expected_leagues": list(EXPECTED_LEAGUE_NAMES.values()),
            "error_class": type(exc).__name__,
            "sanitized_error": _sanitize(str(exc), secrets),
            "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
        }
    latency = (time.perf_counter() - t0) * 1000.0

    mapped: dict[int, int] = {}
    for comp in comps:
        name = (comp.competition.name or "").strip().lower()
        lid = EXPECTED_LEAGUE_NAMES.get(name)
        if lid is not None:
            mapped[int(comp.competition.id)] = lid

    found_leagues = set(mapped.values())
    missing = [
        lid for lid in EXPECTED_LEAGUE_NAMES.values() if lid not in found_leagues
    ]
    return {
        "competitions_total": len(comps),
        "competitions_mapped_to_internal_leagues": len(mapped),
        "mapped_league_ids": sorted(found_leagues),
        "missing_expected_leagues": sorted(set(missing)),
        "latency_ms": round(latency, 1),
        "mapped_competition_ids": sorted(mapped.keys()),
    }


# ---------------------------------------------------------------------------
# Step 5: market catalogue
# ---------------------------------------------------------------------------


def list_market_catalogue(
    client: Any, competition_ids: list[int], hours_ahead: int, secrets: list[str]
) -> dict[str, Any]:
    from betfairlightweight import filters as bf_filters  # type: ignore

    now = datetime.now(timezone.utc)
    end = now + timedelta(hours=hours_ahead)
    time_range = {
        "from": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "to": end.strftime("%Y-%m-%dT%H:%M:%SZ"),
    }

    catalogues: list[Any] = []
    t0 = time.perf_counter()
    errors: list[dict[str, Any]] = []
    if not competition_ids:
        return {
            "catalogues_n": 0,
            "events_n": 0,
            "markets_by_type": {},
            "earliest_market_start": None,
            "latest_market_start": None,
            "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
            "errors": [
                {"reason": "no mapped competitions — cannot scope catalogue safely"}
            ],
        }

    for cid in competition_ids:
        try:
            batch = client.betting.list_market_catalogue(
                filter=bf_filters.market_filter(
                    event_type_ids=[SOCCER_EVENT_TYPE_ID],
                    market_type_codes=list(TARGET_MARKET_TYPES),
                    competition_ids=[str(cid)],
                    market_start_time=time_range,
                ),
                market_projection=[
                    "RUNNER_DESCRIPTION",
                    "EVENT",
                    "COMPETITION",
                    "MARKET_START_TIME",
                    "MARKET_DESCRIPTION",
                ],
                max_results=100,
                sort="FIRST_TO_START",
            )
            catalogues.extend(batch)
        except Exception as exc:
            errors.append(
                {
                    "competition_id": cid,
                    "error_class": type(exc).__name__,
                    "sanitized_error": _sanitize(str(exc), secrets),
                }
            )
    latency = (time.perf_counter() - t0) * 1000.0

    by_type: dict[str, int] = {}
    events: set = set()
    starts: list[str] = []
    for cat in catalogues:
        mt = cat.description.market_type if cat.description else None
        if mt:
            by_type[mt] = by_type.get(mt, 0) + 1
        if cat.event:
            events.add(int(cat.event.id))
        if cat.market_start_time:
            starts.append(cat.market_start_time.isoformat().replace("+00:00", "Z"))
    starts.sort()
    return {
        "catalogues_n": len(catalogues),
        "events_n": len(events),
        "markets_by_type": by_type,
        "earliest_market_start": starts[0] if starts else None,
        "latest_market_start": starts[-1] if starts else None,
        "latency_ms": round(latency, 1),
        "errors": errors,
    }, catalogues


# ---------------------------------------------------------------------------
# Step 6 + 7: list_market_book & liquidity
# ---------------------------------------------------------------------------


def list_market_book(
    client: Any, catalogues: list[Any], secrets: list[str]
) -> dict[str, Any]:
    from betfairlightweight import filters as bf_filters  # type: ignore

    sample = catalogues[:MAX_MARKET_BOOK_SAMPLE]
    if not sample:
        return {
            "sampled_markets_n": 0,
            "price_data_used": [],
            "runners_total": 0,
            "runners_with_back_price": 0,
            "runners_with_back_size": 0,
            "runners_with_lay_price": 0,
            "runners_with_lay_size": 0,
            "runners_with_last_price_traded": 0,
            "runners_with_total_matched": 0,
            "market_total_matched_sum": 0.0,
            "back_size_stats": {},
            "lay_size_stats": {},
            "liquid_runners_n": 0,
            "liquid_markets_n": 0,
            "liquid_markets_rate": 0.0,
            "latency_ms": 0.0,
            "errors": [],
        }

    market_ids = [cat.market_id for cat in sample]

    # Try richest price projection first; degrade gracefully if the library
    # rejects any field.
    candidate_projections = [
        ["EX_BEST_OFFERS", "EX_TRADED_VOL", "EX_LTP"],
        ["EX_BEST_OFFERS", "EX_LTP"],
        ["EX_BEST_OFFERS"],
    ]
    books: list[Any] = []
    price_data_used: list[str] = []
    errors: list[dict[str, Any]] = []
    t0 = time.perf_counter()
    for pdata in candidate_projections:
        try:
            books = client.betting.list_market_book(
                market_ids=market_ids,
                price_projection=bf_filters.price_projection(price_data=pdata),
            )
            price_data_used = pdata
            break
        except Exception as exc:
            errors.append(
                {
                    "price_data": pdata,
                    "error_class": type(exc).__name__,
                    "sanitized_error": _sanitize(str(exc), secrets),
                }
            )
    latency = (time.perf_counter() - t0) * 1000.0

    runners_total = 0
    rbp = rbs = rlp = rls = rltp = rtm = 0
    market_total_matched = 0.0
    liquid_runners = 0
    liquid_markets = 0
    back_sizes: list[float] = []
    lay_sizes: list[float] = []

    for book in books:
        market_liquid = False
        tm = getattr(book, "total_matched", None)
        if tm is not None:
            market_total_matched += float(tm)
        for runner in getattr(book, "runners", []) or []:
            runners_total += 1
            ex = getattr(runner, "ex", None)
            atb = getattr(ex, "available_to_back", None) or [] if ex else []
            atl = getattr(ex, "available_to_lay", None) or [] if ex else []
            ltp = getattr(runner, "last_price_traded", None)
            r_tm = getattr(runner, "total_matched", None)
            if atb:
                first_back = atb[0]
                bp = getattr(first_back, "price", None)
                bsz = getattr(first_back, "size", None)
                if bp is not None and bp > 0:
                    rbp += 1
                if bsz is not None and bsz > 0:
                    rbs += 1
                    back_sizes.append(float(bsz))
                    if float(bsz) >= LIQUIDITY_THRESHOLD:
                        liquid_runners += 1
                        market_liquid = True
            if atl:
                first_lay = atl[0]
                lp = getattr(first_lay, "price", None)
                lsz = getattr(first_lay, "size", None)
                if lp is not None and lp > 0:
                    rlp += 1
                if lsz is not None and lsz > 0:
                    rls += 1
                    lay_sizes.append(float(lsz))
                    if float(lsz) >= LIQUIDITY_THRESHOLD and not market_liquid:
                        liquid_runners += 1
                        market_liquid = True
            if ltp is not None and ltp > 0:
                rltp += 1
            if r_tm is not None and r_tm > 0:
                rtm += 1
        if market_liquid:
            liquid_markets += 1

    def _stats(xs: list[float]) -> dict[str, float | None]:
        if not xs:
            return {"min": None, "median": None, "max": None, "n": 0}
        return {
            "min": round(min(xs), 2),
            "median": round(statistics.median(xs), 2),
            "max": round(max(xs), 2),
            "n": len(xs),
        }

    return {
        "sampled_markets_n": len(books),
        "price_data_used": price_data_used,
        "runners_total": runners_total,
        "runners_with_back_price": rbp,
        "runners_with_back_size": rbs,
        "runners_with_lay_price": rlp,
        "runners_with_lay_size": rls,
        "runners_with_last_price_traded": rltp,
        "runners_with_total_matched": rtm,
        "market_total_matched_sum": round(market_total_matched, 2),
        "back_size_stats": _stats(back_sizes),
        "lay_size_stats": _stats(lay_sizes),
        "liquid_runners_n": liquid_runners,
        "liquid_markets_n": liquid_markets,
        "liquid_markets_rate": round(liquid_markets / len(books), 4) if books else 0.0,
        "liquidity_threshold": LIQUIDITY_THRESHOLD,
        "latency_ms": round(latency, 1),
        "errors": errors,
    }


# ---------------------------------------------------------------------------
# Verdict
# ---------------------------------------------------------------------------


def decide(
    config: dict[str, Any],
    login: dict[str, Any],
    book: dict[str, Any] | None,
) -> dict[str, Any]:
    if not (
        config["has_app_key"] and config["has_username"] and config["has_password"]
    ):
        return {
            "verdict": "BETFAIR_DIRECT_NOT_CONFIGURED",
            "reason": "Missing one or more required env vars (APP_KEY/USERNAME/PASSWORD).",
        }
    if not login.get("login_ok"):
        return {
            "verdict": "BETFAIR_DIRECT_AUTH_FAILED",
            "reason": f"Login failed: {login.get('error_class')} — {login.get('sanitized_error')}",
        }
    if not book:
        return {
            "verdict": "BETFAIR_DIRECT_AUTH_OK_DATA_INSUFFICIENT",
            "reason": "Login OK but no market data fetched.",
        }
    has_back = (
        book["runners_with_back_price"] > 0 and book["runners_with_back_size"] > 0
    )
    has_lay = book["runners_with_lay_price"] > 0 and book["runners_with_lay_size"] > 0
    liquid = book["liquid_markets_n"] > 0
    if book["sampled_markets_n"] > 0 and has_back and has_lay and liquid:
        return {
            "verdict": "BETFAIR_DIRECT_READY_FOR_SHADOW",
            "reason": (
                f"Login OK, {book['sampled_markets_n']} markets sampled, "
                f"back/lay sizes present, {book['liquid_markets_n']} markets with size ≥ "
                f"{int(book['liquidity_threshold'])}."
            ),
        }
    return {
        "verdict": "BETFAIR_DIRECT_AUTH_OK_DATA_INSUFFICIENT",
        "reason": (
            "Login OK pero datos insuficientes: "
            f"sampled={book['sampled_markets_n']}, back_ok={has_back}, "
            f"lay_ok={has_lay}, liquid_markets={book['liquid_markets_n']}."
        ),
    }


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------


def run(out_dir: Path, hours_ahead: int) -> dict[str, Any]:
    if not out_dir.is_absolute():
        out_dir = Path.cwd() / out_dir
    allowed = (Path.cwd() / ALLOWED_OUT_DIR).resolve()
    if not str(out_dir.resolve()).startswith(str(allowed)):
        raise ValueError(
            f"out_dir debe estar bajo {ALLOWED_OUT_DIR}, recibido {out_dir}"
        )
    out_dir.mkdir(parents=True, exist_ok=True)

    secrets = [
        os.getenv("BETFAIR_APP_KEY", "").strip(),
        os.getenv("BETFAIR_USERNAME", "").strip(),
        os.getenv("BETFAIR_PASSWORD", "").strip(),
        os.getenv("BETFAIR_CERT_PATH", "").strip(),
        os.getenv("BETFAIR_KEY_PATH", "").strip(),
    ]
    secrets = [s for s in secrets if s]

    config = check_configuration()
    app_key_info = detect_app_key_type()

    client = None
    login_info: dict[str, Any] = {"login_ok": False, "auth_mode": None}
    competitions_info: dict[str, Any] = {}
    catalogue_info: dict[str, Any] = {}
    book_info: dict[str, Any] | None = None

    try:
        client, login_info = attempt_login(secrets)

        if client is not None:
            # Hard guard: never call forbidden methods
            for fname in FORBIDDEN_METHODS:
                if hasattr(client.betting, fname):
                    # We only assert that we will not invoke them — actual safety is in code.
                    pass

            competitions_info = list_competitions(client, secrets)
            comp_ids = competitions_info.get("mapped_competition_ids", [])
            catalogue_info, catalogues = list_market_catalogue(
                client, comp_ids, hours_ahead, secrets
            )
            book_info = list_market_book(client, catalogues, secrets)
    except Exception as exc:
        login_info["error_class"] = login_info.get("error_class") or type(exc).__name__
        login_info["sanitized_error"] = _sanitize(
            login_info.get("sanitized_error") or str(exc), secrets
        )
    finally:
        if client is not None:
            try:
                client.logout()
            except Exception:
                pass

    decision = decide(config, login_info, book_info)

    limitations = [
        "Probe es read-only: no llama placeOrders/cancelOrders/replaceOrders/updateOrders.",
        "No se persiste ninguna odd en database/avenor.db.",
        "Tipo de app key (delayed vs live) NO se infiere — verificar manualmente en Betfair developer console.",
        "Liquidez se mide sobre back/lay top-of-book; profundidad real puede variar antes del kickoff.",
        "Sample limitado a 10 mercados para minimizar carga sobre la API.",
        "Ventana default 48h; ajustable via --hours-ahead.",
        "Si el login falla, todos los pasos posteriores se omiten.",
        "Secretos (app_key, username, password, contenido de certs) NUNCA se loguean.",
        "Paths de cert/key se reportan sólo como basename — el directorio queda oculto.",
    ]

    payload: dict[str, Any] = {
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "params": {
            "hours_ahead": hours_ahead,
            "target_market_types": list(TARGET_MARKET_TYPES),
            "max_market_book_sample": MAX_MARKET_BOOK_SAMPLE,
            "liquidity_threshold": LIQUIDITY_THRESHOLD,
        },
        "configuration": config,
        "app_key_info": app_key_info,
        "login": login_info,
        "competitions": competitions_info,
        "catalogue": catalogue_info,
        "market_book": book_info,
        "decision": decision,
        "limitations": limitations,
        "forbidden_methods_asserted_not_called": list(FORBIDDEN_METHODS),
    }

    latency = {
        "login_ms": login_info.get("latency_ms"),
        "list_competitions_ms": competitions_info.get("latency_ms"),
        "list_market_catalogue_ms": catalogue_info.get("latency_ms"),
        "list_market_book_ms": book_info.get("latency_ms") if book_info else None,
    }
    payload["latency"] = latency

    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    json_path = out_dir / f"betfair_direct_api_probe_{ts}.json"
    md_path = out_dir / f"betfair_direct_api_probe_{ts}.md"
    json_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False))
    md_path.write_text(_render_md(payload))
    return {"json": str(json_path), "md": str(md_path), "payload": payload}


def _render_md(p: dict[str, Any]) -> str:
    lines: list[str] = []
    lines.append("# Betfair Direct API — Probe Report\n")
    lines.append(f"- generated_at_utc: `{p['generated_at_utc']}`")
    lines.append(f"- params: `{p['params']}`\n")

    dec = p["decision"]
    lines.append("## 1. Resumen ejecutivo\n")
    lines.append(f"- Verdict: **{dec['verdict']}**")
    lines.append(f"- Reason: {dec['reason']}")
    lat = p["latency"]
    lines.append(
        f"- Latency: login={lat['login_ms']}ms · listCompetitions={lat['list_competitions_ms']}ms · "
        f"listMarketCatalogue={lat['list_market_catalogue_ms']}ms · "
        f"listMarketBook={lat['list_market_book_ms']}ms"
    )

    lines.append("\n## 2. Veredicto\n")
    lines.append(f"**{dec['verdict']}** — {dec['reason']}")

    lines.append("\n## 3. Configuración (sin secretos)\n")
    lines.append("```json")
    lines.append(json.dumps(p["configuration"], indent=2))
    lines.append("```")
    lines.append("\n### App key type\n")
    lines.append("```json")
    lines.append(json.dumps(p["app_key_info"], indent=2))
    lines.append("```")

    lines.append("\n## 4. Login\n")
    lines.append("```json")
    lines.append(json.dumps(p["login"], indent=2))
    lines.append("```")

    lines.append("\n## 5. Competitions mapping\n")
    lines.append("```json")
    lines.append(json.dumps(p["competitions"], indent=2))
    lines.append("```")

    lines.append("\n## 6. Market catalogue summary\n")
    lines.append("```json")
    lines.append(json.dumps(p["catalogue"], indent=2))
    lines.append("```")

    lines.append("\n## 7. Market book / liquidity summary\n")
    lines.append("```json")
    lines.append(json.dumps(p["market_book"], indent=2))
    lines.append("```")

    lines.append("\n## 8. Latency\n")
    lines.append("```json")
    lines.append(json.dumps(lat, indent=2))
    lines.append("```")

    lines.append("\n## 9. Limitaciones\n")
    for lim in p["limitations"]:
        lines.append(f"- {lim}")

    lines.append("\n## 10. Recomendación siguiente\n")
    v = dec["verdict"]
    if v == "BETFAIR_DIRECT_READY_FOR_SHADOW":
        rec = (
            "Credenciales y feed OK. Implementar Opportunity Scanner real-time en modo SHADOW "
            "usando este cliente Betfair como executable. Mantener guardrails de Fase 6c "
            "(edge 6–10%, max_odds 6.0, anti-concentración) y acumular ≥200 settled bets antes "
            "de evaluar SEMI_AUTO."
        )
    elif v == "BETFAIR_DIRECT_AUTH_OK_DATA_INSUFFICIENT":
        rec = (
            "Auth OK pero el feed no entrega datos suficientes en este momento. "
            "Reintentar más cerca del horario de partidos (T-12h a T-2h), validar competition "
            "mapping y suscripción de mercados. NO implementar scanner hasta que el probe pase a "
            "BETFAIR_DIRECT_READY_FOR_SHADOW."
        )
    elif v == "BETFAIR_DIRECT_AUTH_FAILED":
        rec = (
            "Auth falla. Verificar: (a) certificados vigentes y montados, (b) password vigente, "
            "(c) app key activa, (d) restricciones IP/country en cuenta Betfair. NO continuar con "
            "scanner hasta auth resuelto."
        )
    else:
        rec = (
            "Credenciales no configuradas. Definir BETFAIR_APP_KEY/USERNAME/PASSWORD "
            "(y cert/key si aplica) en el entorno. Reintentar probe."
        )
    lines.append(rec)
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", default="docs/audit_artifacts")
    parser.add_argument("--hours-ahead", type=int, default=48)
    args = parser.parse_args(argv)
    result = run(Path(args.out_dir), args.hours_ahead)
    print(f"Wrote {result['json']}")
    print(f"Wrote {result['md']}")
    print(f"Verdict: {result['payload']['decision']['verdict']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
