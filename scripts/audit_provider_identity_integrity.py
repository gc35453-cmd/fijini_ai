#!/usr/bin/env python3
"""
Read-only audit for provider-identity integrity bugs.

Target: find siblings of the "technical provider ID used as primary identity
without semantic reconciliation" bug family that produced the free_tier ->
api_football stale fixture_id cutover leak.

Scope (first round):
  1. fixture_statistics namespace anomalies
  2. odds_snapshots semantic duplicate risk
  3. paper_bets uniqueness risk baseline

This script never writes to the database. No remediation, no cleanup.

Usage:
    .venv/bin/python scripts/audit_provider_identity_integrity.py
    .venv/bin/python scripts/audit_provider_identity_integrity.py --db path/to.db --verbose
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Sequence

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = ROOT / "database" / "avenor.db"

SYNTHETIC_THRESHOLD = 9_000_000_000_000

SEVERITY_ORDER = {"active_bug": 0, "historical_debt": 1, "theoretical_risk": 2}


@dataclass
class Finding:
    section: str
    name: str
    category: str  # active_bug | historical_debt | theoretical_risk
    severity: str  # high | medium | low
    count: int
    sample: List[tuple] = field(default_factory=list)
    why: str = ""
    recommendation: str = ""


# ---------- helpers ----------

def _q(conn: sqlite3.Connection, sql: str, params: Sequence = ()) -> list:
    return conn.execute(sql, params).fetchall()


def _scalar(conn: sqlite3.Connection, sql: str, params: Sequence = ()) -> int:
    row = conn.execute(sql, params).fetchone()
    return int(row[0]) if row and row[0] is not None else 0


# ---------- section 1: fixture_statistics ----------

def audit_fixture_statistics(conn: sqlite3.Connection) -> List[Finding]:
    findings: List[Finding] = []

    stale_count = _scalar(
        conn,
        "SELECT COUNT(*) FROM fixture_statistics WHERE fixture_id >= ?",
        (SYNTHETIC_THRESHOLD,),
    )
    stale_sample = _q(
        conn,
        "SELECT fixture_id, team_id, team_name FROM fixture_statistics "
        "WHERE fixture_id >= ? LIMIT 5",
        (SYNTHETIC_THRESHOLD,),
    )
    if stale_count:
        findings.append(Finding(
            section="fixture_statistics",
            name="stale synthetic fixture_id rows",
            category="historical_debt",
            severity="low",
            count=stale_count,
            sample=stale_sample,
            why=(
                "These rows sit on fixture_ids from the free_tier period that "
                "were never reconciled to canonical api_football fixtures. "
                "team_id namespace is provider-foreign, so they cannot be "
                "semantically joined against current data."
            ),
            recommendation=(
                "Delete after the 132 unresolved parent fixtures_results are "
                "manually reconciled or decided-unreconcilable."
            ),
        ))

    empty_name_count = _scalar(
        conn,
        "SELECT COUNT(*) FROM fixture_statistics "
        "WHERE team_name IS NULL OR TRIM(team_name)=''",
    )
    if empty_name_count:
        empty_sample = _q(
            conn,
            "SELECT fixture_id, team_id FROM fixture_statistics "
            "WHERE team_name IS NULL OR TRIM(team_name)='' LIMIT 5",
        )
        overlap_with_stale = _scalar(
            conn,
            "SELECT COUNT(*) FROM fixture_statistics "
            "WHERE (team_name IS NULL OR TRIM(team_name)='') AND fixture_id >= ?",
            (SYNTHETIC_THRESHOLD,),
        )
        category = "historical_debt" if overlap_with_stale == empty_name_count else "active_bug"
        findings.append(Finding(
            section="fixture_statistics",
            name="rows with empty team_name",
            category=category,
            severity="low" if category == "historical_debt" else "medium",
            count=empty_name_count,
            sample=empty_sample,
            why=(
                f"{overlap_with_stale} of {empty_name_count} overlap with "
                "stale synthetic fixture_ids. If the overlap is total, this "
                "is the same legacy residue. If not, some canonical rows "
                "have lost their team label — which breaks any join on name."
            ),
            recommendation=(
                "Confirm full overlap with stale rows; if yes, remediate "
                "alongside (historical_debt). If not, investigate the "
                "non-stale subset as an active ingest bug."
            ),
        ))

    gt2_count = _scalar(
        conn,
        "SELECT COUNT(*) FROM (SELECT fixture_id FROM fixture_statistics "
        "GROUP BY fixture_id HAVING COUNT(*) > 2)",
    )
    if gt2_count:
        gt2_sample = _q(
            conn,
            "SELECT fixture_id, COUNT(*) FROM fixture_statistics "
            "GROUP BY fixture_id HAVING COUNT(*) > 2 LIMIT 5",
        )
        findings.append(Finding(
            section="fixture_statistics",
            name="fixtures with more than 2 team rows",
            category="active_bug",
            severity="high",
            count=gt2_count,
            sample=gt2_sample,
            why=(
                "A fixture has exactly 2 teams. >2 rows means team_id from "
                "different provider namespaces coexists for the same "
                "fixture — identical class to the cutover bug at the stats "
                "layer."
            ),
            recommendation=(
                "Per-fixture inspect: if free_tier team_id rows remain next "
                "to api_football team_id rows, delete the free_tier side."
            ),
        ))

    wrong_team = _q(
        conn,
        """
        SELECT fs.fixture_id, fs.team_id, fs.team_name, fr.home_team, fr.away_team
        FROM fixture_statistics fs
        JOIN fixtures_results fr USING(fixture_id)
        WHERE TRIM(COALESCE(fs.team_name,'')) <> ''
          AND INSTR(LOWER(fr.home_team), LOWER(fs.team_name)) = 0
          AND INSTR(LOWER(fs.team_name), LOWER(fr.home_team)) = 0
          AND INSTR(LOWER(fr.away_team), LOWER(fs.team_name)) = 0
          AND INSTR(LOWER(fs.team_name), LOWER(fr.away_team)) = 0
        LIMIT 200
        """,
    )
    if wrong_team:
        findings.append(Finding(
            section="fixture_statistics",
            name="team_name doesn't match parent home/away (loose substring)",
            category="active_bug",
            severity="high",
            count=len(wrong_team),
            sample=wrong_team[:5],
            why=(
                "Stats are attributed to a team that doesn't belong to the "
                "fixture per its canonical parent. Either wrong fixture_id "
                "or wrong team namespace — both break any ML feature that "
                "joins team-level stats to the home/away side."
            ),
            recommendation=(
                "Inspect a sample manually. If pattern is cross-namespace, "
                "delete. If pattern is string mismatch only (diacritics), "
                "consider widening normalization."
            ),
        ))

    orphan = _scalar(
        conn,
        "SELECT COUNT(*) FROM fixture_statistics fs "
        "LEFT JOIN fixtures_results fr USING(fixture_id) "
        "WHERE fr.fixture_id IS NULL",
    )
    if orphan:
        orphan_sample = _q(
            conn,
            "SELECT fs.fixture_id, fs.team_id, fs.team_name "
            "FROM fixture_statistics fs "
            "LEFT JOIN fixtures_results fr USING(fixture_id) "
            "WHERE fr.fixture_id IS NULL LIMIT 5",
        )
        findings.append(Finding(
            section="fixture_statistics",
            name="orphan rows (no parent fixture)",
            category="active_bug",
            severity="medium",
            count=orphan,
            sample=orphan_sample,
            why=(
                "No FK enforcement; these rows reference a fixture_id that "
                "has no matching fixtures_results row. Invisible to joins "
                "and masks deletions elsewhere."
            ),
            recommendation="Delete orphans.",
        ))

    return findings


# ---------- section 2: odds_snapshots ----------

def audit_odds_snapshots(conn: sqlite3.Connection) -> List[Finding]:
    findings: List[Finding] = []

    null_line_twin = _scalar(
        conn,
        """
        SELECT COUNT(*) FROM odds_snapshots a
        WHERE a.line IS NULL
          AND EXISTS (
              SELECT 1 FROM odds_snapshots b
              WHERE b.fixture_id=a.fixture_id
                AND b.market_id=a.market_id
                AND b.selection_key=a.selection_key
                AND b.provider_selection=a.provider_selection
                AND b.bookmaker_id=a.bookmaker_id
                AND b.source=a.source
                AND b.line IS NOT NULL
          )
        """,
    )
    findings.append(Finding(
        section="odds_snapshots",
        name="NULL-line vs non-NULL twin (same semantic obs)",
        category="theoretical_risk" if null_line_twin == 0 else "active_bug",
        severity="low" if null_line_twin == 0 else "high",
        count=null_line_twin,
        sample=[],
        why=(
            "SQLite UNIQUE treats NULLs as distinct. A row with line=NULL "
            "and an equivalent row with line=2.5 (or any numeric) can "
            "coexist for the same semantic observation. Zero today means "
            "the ingest path has been consistent; stays a theoretical risk "
            "until the UNIQUE is tightened."
        ),
        recommendation=(
            "Add a runtime invariant: line must be NOT NULL for markets "
            "that carry a handicap, NULL otherwise. Validate at ingest."
        ),
    ))

    cross_source_rows = _q(
        conn,
        """
        SELECT fixture_id, market_id, COALESCE(line,-999999), selection_key,
               bookmaker_id, GROUP_CONCAT(DISTINCT source) AS sources
        FROM odds_snapshots
        GROUP BY fixture_id, market_id, COALESCE(line,-999999), selection_key, bookmaker_id
        HAVING COUNT(DISTINCT source) > 1
        """,
    )

    benign_pinnacle = 0
    cutover_leak: list = []
    other_cross: list = []
    for row in cross_source_rows:
        sources = set((row[5] or "").split(","))
        if sources == {"pinnacle_fdc", "pinnacle_fdc_close"}:
            benign_pinnacle += 1
            continue
        if "free_tier" in sources and "api_football" in sources:
            cutover_leak.append(row)
            continue
        other_cross.append(row)

    if cutover_leak:
        findings.append(Finding(
            section="odds_snapshots",
            name="free_tier + api_football semantic twins (cutover leak)",
            category="historical_debt",
            severity="medium",
            count=len(cutover_leak),
            sample=cutover_leak[:5],
            why=(
                "Same semantic odds observation (fixture/market/line/"
                "selection/bookmaker) exists under both provider sources. "
                "The cleanup repointed stale fixture_ids but did not "
                "de-dup against api_football twins because UNIQUE includes "
                "source. Downstream CLV/edge joins double-count these."
            ),
            recommendation=(
                "Review: if api_football row is authoritative, delete the "
                "free_tier twin on canonical fixtures. Document source "
                "priority explicitly."
            ),
        ))

    if other_cross:
        findings.append(Finding(
            section="odds_snapshots",
            name="other cross-source semantic collisions",
            category="theoretical_risk",
            severity="low",
            count=len(other_cross),
            sample=other_cross[:5],
            why=(
                "Same semantic observation under >1 source, outside the "
                "known benign pinnacle_fdc/close pair and the cutover leak."
            ),
            recommendation=(
                "Inspect the source combos manually before acting; may be "
                "legitimate (e.g. betfair_exchange vs api_football as "
                "independent venues)."
            ),
        ))

    findings.append(Finding(
        section="odds_snapshots",
        name="pinnacle_fdc opening/closing pair (benign, reported for baseline)",
        category="theoretical_risk",
        severity="low",
        count=benign_pinnacle,
        sample=[],
        why=(
            "Opening and closing historical snapshots are split by source "
            "string rather than is_closing in the UNIQUE. Benign today but "
            "if the ingest ever unifies the source name, the closing row "
            "would silently overwrite the opening."
        ),
        recommendation=(
            "Add is_closing to the UNIQUE if the source split is ever "
            "collapsed. No action needed today."
        ),
    ))

    return findings


# ---------- section 3: paper_bets ----------

def audit_paper_bets(conn: sqlite3.Connection) -> List[Finding]:
    findings: List[Finding] = []

    collisions = _scalar(
        conn,
        "SELECT COUNT(*) FROM ("
        "  SELECT snapshot_date, fixture_id, market_id, selection FROM paper_bets"
        "  GROUP BY 1,2,3,4 HAVING COUNT(*)>1"
        ")",
    )
    findings.append(Finding(
        section="paper_bets",
        name="actual UNIQUE collisions",
        category="active_bug" if collisions else "theoretical_risk",
        severity="high" if collisions else "low",
        count=collisions,
        sample=[],
        why=(
            "The UNIQUE key does not include bookmaker_exec_id. Two "
            "legitimate picks on the same selection via different "
            "exchanges would collide. Zero today because the pick path "
            "emits one bookmaker per key."
        ),
        recommendation=(
            "None while count==0. If multi-venue routing is ever enabled, "
            "add bookmaker_exec_id to the UNIQUE as a prerequisite."
        ),
    ))

    signal_multi = _scalar(
        conn,
        "SELECT COUNT(*) FROM ("
        "  SELECT snapshot_date, fixture_id, market_id, selection "
        "  FROM prematch_value_signals "
        "  GROUP BY 1,2,3,4 HAVING COUNT(DISTINCT bookmaker_exec_id) > 1"
        ")",
    )
    findings.append(Finding(
        section="paper_bets",
        name="value signals with >1 bookmaker_exec_id per pick-key",
        category="theoretical_risk",
        severity="low",
        count=signal_multi,
        sample=[],
        why=(
            "Upstream check of whether the signal layer ever offers the "
            "same pick via multiple execution bookmakers. Zero today "
            "confirms the collision risk in paper_bets is purely "
            "theoretical given current ingest."
        ),
        recommendation=(
            "Re-run this audit whenever bookmaker routing logic changes."
        ),
    ))

    return findings


# ---------- reporting ----------

def _fmt_sample(sample: list, verbose: bool, limit: int = 3) -> str:
    if not sample:
        return ""
    cap = len(sample) if verbose else min(limit, len(sample))
    lines = [f"      {row}" for row in sample[:cap]]
    if not verbose and len(sample) > cap:
        lines.append(f"      ... ({len(sample)-cap} more)")
    return "\n" + "\n".join(lines)


def _print_section(title: str, findings: List[Finding], verbose: bool) -> None:
    print("-" * 72)
    print(f"## {title}")
    print("-" * 72)
    if not findings:
        print("  (no findings)")
        return
    findings_sorted = sorted(
        findings,
        key=lambda f: (SEVERITY_ORDER.get(f.category, 99), -f.count),
    )
    for f in findings_sorted:
        print(f"  [{f.category}] [{f.severity}] {f.name}")
        print(f"    count: {f.count}")
        if f.sample:
            print(f"    sample:{_fmt_sample(f.sample, verbose)}")
        if f.why:
            print(f"    why: {f.why}")
        if f.recommendation:
            print(f"    next: {f.recommendation}")
        print()


def run(db_path: Path, *, verbose: bool, fail_on_active: bool = False) -> int:
    if not db_path.exists():
        print(f"db not found: {db_path}", file=sys.stderr)
        return 2

    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        fstats = audit_fixture_statistics(conn)
        odds = audit_odds_snapshots(conn)
        pbets = audit_paper_bets(conn)
    finally:
        conn.close()

    print("=" * 72)
    print("provider-identity integrity audit (read-only)")
    print(f"db: {db_path}")
    print("=" * 72)

    _print_section("1. fixture_statistics", fstats, verbose)
    _print_section("2. odds_snapshots", odds, verbose)
    _print_section("3. paper_bets", pbets, verbose)

    all_findings = fstats + odds + pbets
    active = [f for f in all_findings if f.category == "active_bug"]
    debt = [f for f in all_findings if f.category == "historical_debt"]
    theoretical = [f for f in all_findings if f.category == "theoretical_risk"]

    print("=" * 72)
    print("summary")
    print("=" * 72)
    active_count_total = sum(f.count for f in active)
    print(f"  active_bug      : {len(active)}  (rows: {active_count_total})")
    print(f"  historical_debt : {len(debt)}")
    print(f"  theoretical_risk: {len(theoretical)}")

    if fail_on_active and active_count_total > 0:
        print()
        print("FAIL: --fail-on-active set and active_bug rows > 0", file=sys.stderr)
        return 1
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default=str(DEFAULT_DB), help="path to sqlite db")
    parser.add_argument("--verbose", action="store_true", help="expand sample rows")
    parser.add_argument(
        "--fail-on-active",
        action="store_true",
        help="exit 1 if any active_bug finding has count > 0 (pre/post maintenance smoke)",
    )
    args = parser.parse_args()
    return run(Path(args.db), verbose=args.verbose, fail_on_active=args.fail_on_active)


if __name__ == "__main__":
    raise SystemExit(main())
