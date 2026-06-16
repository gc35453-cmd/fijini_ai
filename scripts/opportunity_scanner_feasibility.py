"""Opportunity Scanner — feasibility read-only.

Inventario de fuentes de odds, bookmakers, markets, líneas y mappings disponibles
en `database/avenor.db` para decidir si el Opportunity Scanner semiautomático
(Fase 6a) es factible en su alcance v1 (M1, M5, pre-match).

Sólo lectura. Cualquier intento de write falla.
Sólo escribe en `docs/audit_artifacts/`.
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# Whitelist v1
V1_MARKET_IDS = {1, 5}
REFERENCE_BOOKMAKERS = {4}  # Pinnacle as sharp via api_football
BETFAIR_BOOKMAKER = 100
UNSAFE_FOR_REAL_MONEY = {11}  # 1xBet — feedback_1xbet_exchanges
MIN_FIXTURES_TIER_1 = 50
MIN_FIXTURES_TIER_2 = 10
ALLOWED_OUT_DIR = Path("docs/audit_artifacts")


def _open_ro(db_path: str) -> sqlite3.Connection:
    uri = f"file:{db_path}?mode=ro"
    con = sqlite3.connect(uri, uri=True)
    con.row_factory = sqlite3.Row
    return con


def _writes_blocked(con: sqlite3.Connection) -> bool:
    try:
        con.execute("CREATE TABLE __feas_writeprobe (x INTEGER)")
    except sqlite3.OperationalError:
        return True
    return False


def _sources(con: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = con.execute("""
        SELECT source, COUNT(*) AS rows, COUNT(DISTINCT fixture_id) AS fixtures,
               MIN(captured_at_utc) AS first_captured,
               MAX(captured_at_utc) AS last_captured
          FROM odds_snapshots
         GROUP BY source
         ORDER BY rows DESC
        """).fetchall()
    return [dict(r) for r in rows]


def _bookmaker_coverage(
    con: sqlite3.Connection, since: str | None
) -> list[dict[str, Any]]:
    where = "WHERE captured_at_utc > ?" if since else ""
    args = (since,) if since else ()
    rows = con.execute(
        f"""
        SELECT source, bookmaker_id, bookmaker_name,
               COUNT(*) AS rows,
               COUNT(DISTINCT fixture_id) AS fixtures
          FROM odds_snapshots
          {where}
         GROUP BY source, bookmaker_id, bookmaker_name
         ORDER BY rows DESC
        """,
        args,
    ).fetchall()
    return [dict(r) for r in rows]


def _market_coverage(
    con: sqlite3.Connection, since: str | None
) -> list[dict[str, Any]]:
    where = "WHERE captured_at_utc > ?" if since else ""
    args = (since,) if since else ()
    rows = con.execute(
        f"""
        SELECT source, market_id, market_key,
               COUNT(*) AS rows,
               COUNT(DISTINCT fixture_id) AS fixtures
          FROM odds_snapshots
          {where}
         GROUP BY source, market_id, market_key
         ORDER BY fixtures DESC
        """,
        args,
    ).fetchall()
    return [dict(r) for r in rows]


def _line_coverage(con: sqlite3.Connection, since: str | None) -> list[dict[str, Any]]:
    where = "WHERE market_id IN (1,5)"
    args: tuple[Any, ...] = ()
    if since:
        where += " AND captured_at_utc > ?"
        args = (since,)
    rows = con.execute(
        f"""
        SELECT source, market_id, market_key, selection_key, line,
               COUNT(*) AS rows,
               COUNT(DISTINCT fixture_id) AS fixtures
          FROM odds_snapshots
          {where}
         GROUP BY source, market_id, market_key, selection_key, line
         ORDER BY fixtures DESC
        """,
        args,
    ).fetchall()
    return [dict(r) for r in rows]


def _reference_executable_overlap(
    con: sqlite3.Connection, since: str | None
) -> list[dict[str, Any]]:
    since_clause = "AND captured_at_utc > ?" if since else ""
    args = (since, since) if since else ()
    rows = con.execute(
        f"""
        WITH ref AS (
          SELECT DISTINCT fixture_id, market_id, selection_key,
                 COALESCE(line, -999) AS line_key
            FROM odds_snapshots
           WHERE source='api_football' AND bookmaker_id=4 AND market_id IN (1,5) {since_clause}
        ),
        exe AS (
          SELECT DISTINCT fixture_id, market_id, selection_key,
                 COALESCE(line, -999) AS line_key,
                 bookmaker_id, bookmaker_name
            FROM odds_snapshots
           WHERE source='api_football' AND bookmaker_id <> 4 AND market_id IN (1,5) {since_clause}
        )
        SELECT exe.bookmaker_id, exe.bookmaker_name, exe.market_id,
               COUNT(DISTINCT exe.fixture_id) AS overlapping_fixtures
          FROM ref JOIN exe USING(fixture_id, market_id, selection_key, line_key)
         GROUP BY exe.bookmaker_id, exe.bookmaker_name, exe.market_id
         ORDER BY overlapping_fixtures DESC
        """,
        args,
    ).fetchall()
    return [dict(r) for r in rows]


def _betfair_executable_overlap(
    con: sqlite3.Connection, since: str | None
) -> list[dict[str, Any]]:
    since_clause = "AND captured_at_utc > ?" if since else ""
    args = (since, since) if since else ()
    rows = con.execute(
        f"""
        WITH bex AS (
          SELECT DISTINCT fixture_id, market_id, selection_key,
                 COALESCE(line, -999) AS line_key
            FROM odds_snapshots
           WHERE source='betfair_exchange' AND market_id IN (1,5) {since_clause}
        ),
        exe AS (
          SELECT DISTINCT fixture_id, market_id, selection_key,
                 COALESCE(line, -999) AS line_key,
                 bookmaker_id, bookmaker_name
            FROM odds_snapshots
           WHERE source='api_football' AND market_id IN (1,5) {since_clause}
        )
        SELECT exe.bookmaker_id, exe.bookmaker_name, exe.market_id,
               COUNT(DISTINCT exe.fixture_id) AS overlapping_fixtures
          FROM bex JOIN exe USING(fixture_id, market_id, selection_key, line_key)
         GROUP BY exe.bookmaker_id, exe.bookmaker_name, exe.market_id
         ORDER BY overlapping_fixtures DESC
        """,
        args,
    ).fetchall()
    return [dict(r) for r in rows]


def _league_coverage(
    con: sqlite3.Connection, since: str | None
) -> list[dict[str, Any]]:
    where = "WHERE os.market_id IN (1,5)"
    args: tuple[Any, ...] = ()
    if since:
        where += " AND os.captured_at_utc > ?"
        args = (since,)
    rows = con.execute(
        f"""
        SELECT fr.league_id,
               os.source,
               COUNT(DISTINCT os.fixture_id) AS fixtures
          FROM odds_snapshots os
          JOIN fixtures_results fr ON fr.fixture_id = os.fixture_id
          {where}
         GROUP BY fr.league_id, os.source
         ORDER BY fr.league_id, os.source
        """,
        args,
    ).fetchall()
    return [dict(r) for r in rows]


def _mapping_completeness(con: sqlite3.Connection, since: str | None) -> dict[str, Any]:
    where = "WHERE market_id IN (1,5)"
    args: tuple[Any, ...] = ()
    if since:
        where += " AND captured_at_utc > ?"
        args = (since,)
    total = con.execute(
        f"SELECT COUNT(*) AS n FROM odds_snapshots {where}", args
    ).fetchone()["n"]
    missing_selection = con.execute(
        f"SELECT COUNT(*) AS n FROM odds_snapshots {where} AND (selection_key IS NULL OR selection_key='')",
        args,
    ).fetchone()["n"]
    m5_missing_line = con.execute(
        f"SELECT COUNT(*) AS n FROM odds_snapshots {where} AND market_id=5 AND line IS NULL",
        args,
    ).fetchone()["n"]
    missing_bookmaker = con.execute(
        f"SELECT COUNT(*) AS n FROM odds_snapshots {where} AND (bookmaker_id IS NULL)",
        args,
    ).fetchone()["n"]
    return {
        "total_rows_m1_m5": total,
        "missing_selection_key": missing_selection,
        "m5_missing_line": m5_missing_line,
        "missing_bookmaker_id": missing_bookmaker,
        "mapping_confidence_pct": round(
            100.0
            * (total - missing_selection - m5_missing_line - missing_bookmaker)
            / max(total, 1),
            3,
        ),
    }


def _tier_recommendation(bookmakers: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Aplica heurística básica de tiering por bookmaker para M1/M5 sobre api_football."""
    recs: list[dict[str, Any]] = []
    # agregamos por bookmaker_id sumando fixtures sobre source api_football
    agg: dict[int, dict[str, Any]] = {}
    for row in bookmakers:
        if row["source"] != "api_football":
            continue
        bid = row["bookmaker_id"]
        agg.setdefault(
            bid,
            {
                "bookmaker_id": bid,
                "bookmaker_name": row["bookmaker_name"],
                "fixtures": 0,
            },
        )
        agg[bid]["fixtures"] += row["fixtures"]
    for bid, row in agg.items():
        if bid in REFERENCE_BOOKMAKERS:
            tier = "REFERENCE_ONLY"
            reason = "sharp reference, no se apuesta contra ella en v1"
        elif bid in UNSAFE_FOR_REAL_MONEY:
            tier = "TIER_2_SHADOW_ONLY"
            reason = "flagged unsafe para dinero real (feedback_1xbet_exchanges)"
        elif row["fixtures"] >= MIN_FIXTURES_TIER_1:
            tier = "TIER_1_CONFIRMABLE"
            reason = f"cobertura >= {MIN_FIXTURES_TIER_1} fixtures"
        elif row["fixtures"] >= MIN_FIXTURES_TIER_2:
            tier = "TIER_2_SHADOW_ONLY"
            reason = f"cobertura entre {MIN_FIXTURES_TIER_2} y {MIN_FIXTURES_TIER_1} fixtures"
        else:
            tier = "TIER_3_BLOCKED"
            reason = f"cobertura < {MIN_FIXTURES_TIER_2} fixtures"
        recs.append({**row, "tier": tier, "reason": reason})
    recs.sort(key=lambda r: r["fixtures"], reverse=True)
    return recs


def _go_decision(
    overlap_apif: list[dict[str, Any]],
    overlap_bex: list[dict[str, Any]],
    tier_recs: list[dict[str, Any]],
    mapping: dict[str, Any],
) -> dict[str, Any]:
    tier1 = [r for r in tier_recs if r["tier"] == "TIER_1_CONFIRMABLE"]
    has_sharp_ref = any(r["overlapping_fixtures"] > 0 for r in overlap_apif) or any(
        r["overlapping_fixtures"] > 0 for r in overlap_bex
    )
    if not has_sharp_ref:
        return {
            "decision": "NEEDS_ODDS_SOURCE",
            "reason": "No hay overlap simultáneo entre reference y executable.",
        }
    if mapping["mapping_confidence_pct"] < 95.0:
        return {
            "decision": "NEEDS_MAPPING",
            "reason": f"mapping_confidence={mapping['mapping_confidence_pct']:.2f}% < 95%",
        }
    if not tier1:
        return {
            "decision": "GO_IMPLEMENT_SHADOW_SCANNER",
            "reason": (
                "Hay sharp ref + mapping OK pero ningún bookmaker ejecutable alcanza TIER_1. "
                "Recomendado iniciar en SHADOW para calibrar antes de SEMI_AUTO."
            ),
        }
    return {
        "decision": "GO_IMPLEMENT_SHADOW_SCANNER",
        "reason": (
            f"TIER_1 candidates: {[r['bookmaker_name'] for r in tier1]}. "
            "Arrancar en SHADOW, subir a SEMI_AUTO por (league, market, bookmaker) post-calibración."
        ),
    }


def run(db_path: str, out_dir: Path, since: str | None) -> dict[str, Any]:
    if not out_dir.is_absolute():
        out_dir = Path.cwd() / out_dir
    allowed = (Path.cwd() / ALLOWED_OUT_DIR).resolve()
    if not str(out_dir.resolve()).startswith(str(allowed)):
        raise ValueError(
            f"out_dir debe estar bajo {ALLOWED_OUT_DIR}, recibido {out_dir}"
        )
    out_dir.mkdir(parents=True, exist_ok=True)

    con = _open_ro(db_path)
    if not _writes_blocked(con):
        raise RuntimeError("DB no abierta en read-only — abortando.")

    payload: dict[str, Any] = {
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "db_path": db_path,
        "since": since,
        "scope": {"markets": sorted(V1_MARKET_IDS), "mode": "v1 pre-match"},
        "sources": _sources(con),
        "bookmakers": _bookmaker_coverage(con, since),
        "markets": _market_coverage(con, since),
        "lines": _line_coverage(con, since),
        "league_coverage": _league_coverage(con, since),
        "mapping_completeness": _mapping_completeness(con, since),
        "reference_executable_overlap_apif_pinnacle": _reference_executable_overlap(
            con, since
        ),
        "reference_executable_overlap_betfair_ex": _betfair_executable_overlap(
            con, since
        ),
    }
    payload["tier_recommendation"] = _tier_recommendation(payload["bookmakers"])
    payload["go_decision"] = _go_decision(
        payload["reference_executable_overlap_apif_pinnacle"],
        payload["reference_executable_overlap_betfair_ex"],
        payload["tier_recommendation"],
        payload["mapping_completeness"],
    )

    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    json_path = out_dir / f"opportunity_scanner_feasibility_{ts}.json"
    md_path = out_dir / f"opportunity_scanner_feasibility_{ts}.md"
    json_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False))
    md_path.write_text(_render_md(payload))
    return {"json": str(json_path), "md": str(md_path), "payload": payload}


def _render_md(p: dict[str, Any]) -> str:
    lines: list[str] = []
    lines.append("# Opportunity Scanner — Feasibility Report\n")
    lines.append(f"- generated_at_utc: `{p['generated_at_utc']}`")
    lines.append(f"- db_path: `{p['db_path']}`")
    lines.append(f"- since: `{p['since']}`")
    lines.append(f"- scope: `{p['scope']}`\n")

    dec = p["go_decision"]
    lines.append("## GO decision\n")
    lines.append(f"**{dec['decision']}** — {dec['reason']}\n")

    lines.append("## Sources\n")
    lines.append("| source | rows | fixtures | first | last |")
    lines.append("|---|---:|---:|---|---|")
    for r in p["sources"]:
        lines.append(
            f"| {r['source']} | {r['rows']} | {r['fixtures']} | {r['first_captured']} | {r['last_captured']} |"
        )

    lines.append("\n## Bookmakers (recent window)\n")
    lines.append("| source | bookmaker_id | bookmaker | rows | fixtures |")
    lines.append("|---|---:|---|---:|---:|")
    for r in p["bookmakers"][:30]:
        lines.append(
            f"| {r['source']} | {r['bookmaker_id']} | {r['bookmaker_name']} | {r['rows']} | {r['fixtures']} |"
        )

    lines.append("\n## Markets (recent window)\n")
    lines.append("| source | market_id | market_key | fixtures |")
    lines.append("|---|---:|---|---:|")
    for r in p["markets"][:30]:
        lines.append(
            f"| {r['source']} | {r['market_id']} | {r['market_key']} | {r['fixtures']} |"
        )

    lines.append(
        "\n## Sharp ref (api_football Pinnacle) × Executable overlap (M1/M5)\n"
    )
    lines.append("| executable_bookmaker | market_id | overlapping_fixtures |")
    lines.append("|---|---:|---:|")
    for r in p["reference_executable_overlap_apif_pinnacle"]:
        lines.append(
            f"| {r['bookmaker_name']} ({r['bookmaker_id']}) | {r['market_id']} | {r['overlapping_fixtures']} |"
        )

    lines.append("\n## Betfair Exchange × Executable overlap (M1/M5)\n")
    lines.append("| executable_bookmaker | market_id | overlapping_fixtures |")
    lines.append("|---|---:|---:|")
    for r in p["reference_executable_overlap_betfair_ex"]:
        lines.append(
            f"| {r['bookmaker_name']} ({r['bookmaker_id']}) | {r['market_id']} | {r['overlapping_fixtures']} |"
        )

    lines.append("\n## Tier recommendation (api_football bookmakers, M1/M5)\n")
    lines.append("| bookmaker | fixtures | tier | reason |")
    lines.append("|---|---:|---|---|")
    for r in p["tier_recommendation"]:
        lines.append(
            f"| {r['bookmaker_name']} ({r['bookmaker_id']}) | {r['fixtures']} | {r['tier']} | {r['reason']} |"
        )

    lines.append("\n## Mapping completeness (M1/M5)\n")
    m = p["mapping_completeness"]
    lines.append(f"- rows total M1/M5: {m['total_rows_m1_m5']}")
    lines.append(f"- missing selection_key: {m['missing_selection_key']}")
    lines.append(f"- M5 rows con line NULL: {m['m5_missing_line']}")
    lines.append(f"- missing bookmaker_id: {m['missing_bookmaker_id']}")
    lines.append(f"- mapping_confidence_pct: **{m['mapping_confidence_pct']}%**")

    lines.append("\n## League coverage (recent window)\n")
    lines.append("| league_id | source | fixtures |")
    lines.append("|---:|---|---:|")
    for r in p["league_coverage"]:
        lines.append(f"| {r['league_id']} | {r['source']} | {r['fixtures']} |")

    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default="database/avenor.db")
    parser.add_argument("--out-dir", default="docs/audit_artifacts")
    parser.add_argument(
        "--since",
        default="2026-04-01",
        help="ISO timestamp para acotar la ventana reciente (default: 2026-04-01)",
    )
    args = parser.parse_args(argv)
    out_dir = Path(args.out_dir)
    result = run(args.db, out_dir, args.since)
    print(f"Wrote {result['json']}")
    print(f"Wrote {result['md']}")
    print(f"Decision: {result['payload']['go_decision']['decision']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
