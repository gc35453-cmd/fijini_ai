#!/usr/bin/env python3
"""
One-shot idempotent reconciliation of stale synthetic fixture_ids left over
from the DATA_SOURCE_MODE=free_tier period (football-data.org).

The free-tier client (backend/services/free_tier_provider/football_data_org_client.py)
generated fixture_ids of the form `9{YYMMDD}{home_id%1000:03d}{away_id%1000:03d}`
(range 9_000_000_000_000+). After cutover to api_football, the same matches were
re-ingested with the real API-Football fixture_id, but the upsert keys on
fixture_id, so the synthetic rows were never replaced.

This script:
  1. Identifies stale rows in fixtures_results (fixture_id > 9e12).
  2. Resolves each to its canonical api_football fixture_id by semantic match
     (league_id, season, kickoff date, normalized team names).
  3. Repoints downstream references on resolvable rows:
        odds_snapshots, prematch_value_signals, paper_bets
     For fixture_statistics, the stale rows are empty placeholders (the free
     tier never provided real stats) AND their team_id is in a different
     namespace (football-data.org), so they cannot be repointed safely. They
     are deleted only when the parent fixture has been reconciled.
  4. Deletes stale fixtures_results rows that were fully reconciled.
  5. Leaves unresolved rows untouched and reports them.

Idempotent: a second run produces zero changes.

Usage:
    .venv/bin/python scripts/cleanup_stale_synthetic_fixtures.py --dry-run
    .venv/bin/python scripts/cleanup_stale_synthetic_fixtures.py
    .venv/bin/python scripts/cleanup_stale_synthetic_fixtures.py --db path/to.db
"""
from __future__ import annotations

import argparse
import datetime as _dt
import re
import sqlite3
import sys
import unicodedata
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = ROOT / "database" / "avenor.db"

SYNTHETIC_THRESHOLD = 9_000_000_000_000

# Tokens that are noise across providers (legal forms, sponsor codes, abbrevs).
_NOISE_TOKENS = {
    "fc", "cf", "ac", "as", "sc", "sv", "sg", "rc", "cd", "ud", "ca", "afc",
    "bsc", "vfb", "vfl", "tsv", "tsg", "fsv", "msv", "ssv", "ssc", "spvgg",
    "borussia", "club", "the", "de", "real", "deportivo", "gimnastico",
    "1.", "1", "05", "04", "06", "08", "09", "1899", "1900", "1903", "1907",
    "1909", "1911", "1928",
}


def _team_tokens(name: Optional[str]) -> frozenset:
    """Return the normalized non-noise token set for a team name."""
    if not name:
        return frozenset()
    s = unicodedata.normalize("NFKD", name)
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.lower()
    s = re.sub(r"[^a-z0-9\s]", " ", s)
    return frozenset(t for t in s.split() if t and t not in _NOISE_TOKENS)


def _tokens_match(a: frozenset, b: frozenset) -> bool:
    """Match if either side is a non-empty subset of the other."""
    if not a or not b:
        return False
    return a.issubset(b) or b.issubset(a)


def _kickoff_date(kickoff_utc: str) -> str:
    return (kickoff_utc or "")[:10]


def build_canonical_index(
    conn: sqlite3.Connection,
) -> Dict[Tuple[int, int, str], List[Tuple[frozenset, frozenset, int]]]:
    """Group canonical fixtures by (league_id, season, date).

    Returns: (league, season, date) -> list of (home_tokens, away_tokens, fixture_id)
    Used for token-set subset matching.
    """
    cur = conn.execute(
        """
        SELECT fixture_id, league_id, season, kickoff_utc, home_team, away_team
        FROM fixtures_results
        WHERE fixture_id < ?
        """,
        (SYNTHETIC_THRESHOLD,),
    )
    index: Dict[Tuple[int, int, str], List[Tuple[frozenset, frozenset, int]]] = defaultdict(list)
    for fid, lg, season, kickoff, home, away in cur:
        ht, at = _team_tokens(home), _team_tokens(away)
        if not ht or not at:
            continue
        index[(lg, season, _kickoff_date(kickoff))].append((ht, at, int(fid)))
    return index


def resolve_stale_mapping(
    conn: sqlite3.Connection,
    canonical_index: Dict[Tuple[int, int, str], List[Tuple[frozenset, frozenset, int]]],
) -> Tuple[Dict[int, int], List[Tuple[int, str]]]:
    """Return (resolved_map, unresolved).

    Match logic: same (league, season, date), then home/away token sets must
    each be subset-compatible with exactly ONE canonical fixture in that bucket.
    Multiple matches → ambiguous → unresolved (not touched).
    """
    cur = conn.execute(
        """
        SELECT fixture_id, league_id, season, kickoff_utc, home_team, away_team
        FROM fixtures_results
        WHERE fixture_id >= ?
        """,
        (SYNTHETIC_THRESHOLD,),
    )
    resolved: Dict[int, int] = {}
    unresolved: List[Tuple[int, str]] = []
    for fid, lg, season, kickoff, home, away in cur:
        ht, at = _team_tokens(home), _team_tokens(away)
        if not ht or not at:
            unresolved.append((int(fid), "empty_team_name"))
            continue
        d = _kickoff_date(kickoff)
        try:
            base = _dt.date.fromisoformat(d)
            day_window = [
                (base - _dt.timedelta(days=1)).isoformat(),
                d,
                (base + _dt.timedelta(days=1)).isoformat(),
            ]
        except ValueError:
            day_window = [d]
        seen: set = set()
        matches: List[int] = []
        for dd in day_window:
            for (cht, cat, cfid) in canonical_index.get((lg, season, dd), []):
                if cfid in seen:
                    continue
                if _tokens_match(ht, cht) and _tokens_match(at, cat):
                    seen.add(cfid)
                    matches.append(cfid)
        if len(matches) == 1:
            resolved[int(fid)] = matches[0]
        elif not matches:
            unresolved.append((int(fid), f"no_canonical_match l={lg} s={season} d={_kickoff_date(kickoff)} h={sorted(ht)} a={sorted(at)}"))
        else:
            unresolved.append((int(fid), f"ambiguous_match l={lg} s={season} d={_kickoff_date(kickoff)} matches={matches}"))
    return resolved, unresolved


# ---------- per-table repoint helpers ----------

def _repoint_table(
    conn: sqlite3.Connection,
    table: str,
    resolved: Dict[int, int],
    *,
    pk_select: str,
    dry_run: bool,
) -> Tuple[int, int]:
    """Repoint a child table from stale -> canonical fixture_id.

    Strategy: for each stale fixture_id with rows, attempt to UPDATE each row's
    fixture_id to canonical. On UNIQUE collision (canonical already has the
    equivalent row), DELETE the stale row instead — canonical wins.

    Returns (repointed_count, dropped_due_to_collision).
    """
    repointed = 0
    dropped = 0
    if not resolved:
        return 0, 0
    stale_ids = tuple(resolved.keys())
    placeholders = ",".join("?" * len(stale_ids))
    rows = conn.execute(
        f"SELECT {pk_select}, fixture_id FROM {table} WHERE fixture_id IN ({placeholders})",
        stale_ids,
    ).fetchall()
    for row in rows:
        pk_value = row[0]
        stale_fid = int(row[1])
        canonical = resolved[stale_fid]
        if dry_run:
            repointed += 1
            continue
        try:
            conn.execute(
                f"UPDATE {table} SET fixture_id = ? WHERE {pk_select} = ?",
                (canonical, pk_value),
            )
            repointed += 1
        except sqlite3.IntegrityError:
            conn.execute(
                f"DELETE FROM {table} WHERE {pk_select} = ?",
                (pk_value,),
            )
            dropped += 1
    return repointed, dropped


def _delete_stats_for_resolved(
    conn: sqlite3.Connection,
    resolved: Dict[int, int],
    *,
    dry_run: bool,
) -> int:
    """Delete fixture_statistics rows for stale fixtures that have a canonical.

    Free-tier stats are placeholder zeros with foreign team_id namespace; they
    cannot be repointed without corrupting joins. Canonical stats (if any) come
    from API-Football directly via the regular ingest path.
    """
    if not resolved:
        return 0
    stale_ids = tuple(resolved.keys())
    placeholders = ",".join("?" * len(stale_ids))
    cnt = conn.execute(
        f"SELECT COUNT(*) FROM fixture_statistics WHERE fixture_id IN ({placeholders})",
        stale_ids,
    ).fetchone()[0]
    if not dry_run and cnt:
        conn.execute(
            f"DELETE FROM fixture_statistics WHERE fixture_id IN ({placeholders})",
            stale_ids,
        )
    return int(cnt)


def _delete_fixtures(
    conn: sqlite3.Connection,
    resolved: Dict[int, int],
    *,
    dry_run: bool,
) -> int:
    """Delete reconciled stale fixtures_results rows.

    Only deletes fixtures whose downstream references have already been
    repointed/cleaned. Caller is responsible for invoking this AFTER all
    repoints succeeded for the same `resolved` map.
    """
    if not resolved:
        return 0
    stale_ids = tuple(resolved.keys())
    placeholders = ",".join("?" * len(stale_ids))
    if dry_run:
        return len(stale_ids)
    conn.execute(
        f"DELETE FROM fixtures_results WHERE fixture_id IN ({placeholders})",
        stale_ids,
    )
    return len(stale_ids)


# ---------- guards ----------

def assert_no_open_bets_on_stale(conn: sqlite3.Connection) -> None:
    """Refuse to operate if any open paper_bet references a stale fixture_id."""
    n = conn.execute(
        """
        SELECT COUNT(*) FROM paper_bets
        WHERE fixture_id >= ?
          AND result IS NULL
          AND COALESCE(execution_status, '') != 'skipped'
        """,
        (SYNTHETIC_THRESHOLD,),
    ).fetchone()[0]
    if n:
        raise SystemExit(f"refusing to run: {n} open paper_bets reference stale fixture_ids")


# ---------- orchestration ----------

def run(db_path: Path, *, dry_run: bool, verbose: bool) -> int:
    if not db_path.exists():
        print(f"db not found: {db_path}", file=sys.stderr)
        return 2

    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        assert_no_open_bets_on_stale(conn)

        stale_total = conn.execute(
            "SELECT COUNT(*) FROM fixtures_results WHERE fixture_id >= ?",
            (SYNTHETIC_THRESHOLD,),
        ).fetchone()[0]

        canonical_index = build_canonical_index(conn)
        resolved, unresolved = resolve_stale_mapping(conn, canonical_index)
        ambiguous_count = sum(1 for _, r in unresolved if r.startswith("ambiguous"))

        if dry_run:
            conn.execute("BEGIN")
        else:
            conn.execute("BEGIN IMMEDIATE")

        odds_repointed, odds_dropped = _repoint_table(
            conn, "odds_snapshots", resolved, pk_select="id", dry_run=dry_run
        )
        pvs_repointed, pvs_dropped = _repoint_table(
            conn, "prematch_value_signals", resolved, pk_select="id", dry_run=dry_run
        )
        bets_repointed, bets_dropped = _repoint_table(
            conn, "paper_bets", resolved, pk_select="id", dry_run=dry_run
        )
        stats_deleted = _delete_stats_for_resolved(conn, resolved, dry_run=dry_run)
        fixtures_deleted = _delete_fixtures(conn, resolved, dry_run=dry_run)

        if dry_run:
            conn.execute("ROLLBACK")
        else:
            conn.execute("COMMIT")

        unresolved_total = len(unresolved)
        print("=" * 64)
        print(f"cleanup_stale_synthetic_fixtures (dry_run={dry_run})")
        print("=" * 64)
        print(f"  stale fixtures_results found:        {stale_total}")
        print(f"  reconciled (resolved -> canonical):  {len(resolved)}")
        print(f"  unresolved:                          {unresolved_total}")
        print(f"  ambiguous matches (skipped):         {ambiguous_count}")
        print()
        print("  repointed downstream rows:")
        print(f"    odds_snapshots:           {odds_repointed} (dropped on collision: {odds_dropped})")
        print(f"    prematch_value_signals:   {pvs_repointed} (dropped on collision: {pvs_dropped})")
        print(f"    paper_bets:               {bets_repointed} (dropped on collision: {bets_dropped})")
        print(f"    fixture_statistics:       0 repointed, {stats_deleted} deleted (placeholder rows)")
        print()
        print(f"  fixtures_results deleted:            {fixtures_deleted}")
        print()
        if verbose and unresolved:
            print("  unresolved sample (first 20):")
            for fid, reason in unresolved[:20]:
                print(f"    {fid}  {reason}")
        return 0
    finally:
        conn.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default=str(DEFAULT_DB), help="path to sqlite db")
    parser.add_argument("--dry-run", action="store_true", help="print plan without writing")
    parser.add_argument("--verbose", action="store_true", help="print unresolved samples")
    args = parser.parse_args()
    return run(Path(args.db), dry_run=args.dry_run, verbose=args.verbose)


if __name__ == "__main__":
    raise SystemExit(main())
