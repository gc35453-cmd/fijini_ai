#!/usr/bin/env python3
"""
Read-only audit for stale synthetic fixture residue left unresolved after cleanup.

Focus:
  - fixtures_results rows with synthetic fixture_id still unresolved
  - fixture_statistics rows hanging from that unresolved universe

This script never writes to the database.

Usage:
    .venv/bin/python scripts/audit_unresolved_fixture_residue.py
    .venv/bin/python scripts/audit_unresolved_fixture_residue.py --db path/to.db
"""
from __future__ import annotations

import argparse
import difflib
import runpy
import sqlite3
import sys
import unicodedata
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import DefaultDict, Dict, Iterable, List, Sequence, Set, Tuple

ROOT = Path(__file__).resolve().parents[1]
TEAM_MAPPER_PATH = ROOT / "backend" / "services" / "free_tier_provider" / "team_mapper.py"
NOISE_TOKENS = {"fc", "sc", "cf", "ac", "ud", "as", "rc", "cd", "ca", "afc", "the", "de"}
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.cleanup_stale_synthetic_fixtures import (  # noqa: E402
    DEFAULT_DB,
    SYNTHETIC_THRESHOLD,
    build_canonical_index,
    resolve_stale_mapping,
)


def _simplify(name: str) -> str:
    s = unicodedata.normalize("NFKD", name or "")
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return " ".join(s.split())


def _token_set(name: str) -> Set[str]:
    return {t for t in _simplify(name).split() if t and t not in NOISE_TOKENS}


def _alias_forms_builder() -> Dict[str, Set[str]]:
    namespace = runpy.run_path(str(TEAM_MAPPER_PATH))
    merged: Dict[str, int] = namespace["_MERGED_MAP"]
    by_id: DefaultDict[int, Set[str]] = defaultdict(set)
    simp_to_ids: DefaultDict[str, Set[int]] = defaultdict(set)
    for raw_name, team_id in merged.items():
        by_id[int(team_id)].add(_simplify(raw_name))
        simp_to_ids[_simplify(raw_name)].add(int(team_id))

    alias_forms: Dict[str, Set[str]] = {}
    for simplified_name, team_ids in simp_to_ids.items():
        forms = {simplified_name}
        for team_id in team_ids:
            forms.update(by_id[team_id])
        alias_forms[simplified_name] = forms
    return alias_forms


ALIAS_FORMS = _alias_forms_builder()


def _team_match(legacy_name: str, canonical_name: str) -> bool:
    legacy_simple = _simplify(legacy_name)
    canonical_simple = _simplify(canonical_name)
    if canonical_simple in ALIAS_FORMS.get(legacy_simple, {legacy_simple}):
        return True
    legacy_tokens = _token_set(legacy_name)
    canonical_tokens = _token_set(canonical_name)
    if legacy_tokens and canonical_tokens and (
        legacy_tokens.issubset(canonical_tokens) or canonical_tokens.issubset(legacy_tokens)
    ):
        return True
    if legacy_simple in canonical_simple or canonical_simple in legacy_simple:
        return True
    return difflib.SequenceMatcher(None, legacy_simple, canonical_simple).ratio() >= 0.8


def _scalar(conn: sqlite3.Connection, sql: str, params: Sequence = ()) -> int:
    row = conn.execute(sql, params).fetchone()
    return int(row[0]) if row and row[0] is not None else 0


def _days_between(conn: sqlite3.Connection, lhs_kickoff: str, rhs_kickoff: str) -> int:
    row = conn.execute(
        "SELECT ABS(julianday(substr(?,1,10)) - julianday(substr(?,1,10)))",
        (lhs_kickoff, rhs_kickoff),
    ).fetchone()
    return int(row[0] or 0)


def _load_unresolved_rows(conn: sqlite3.Connection) -> List[sqlite3.Row]:
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            """
            SELECT fixture_id, league_id, season, kickoff_utc, home_team, away_team, status
            FROM fixtures_results
            WHERE fixture_id >= ?
            ORDER BY league_id, season, kickoff_utc
            """,
            (SYNTHETIC_THRESHOLD,),
        ).fetchall()
        return list(rows)
    finally:
        conn.row_factory = None


def _bucket_canonical_rows(conn: sqlite3.Connection) -> DefaultDict[Tuple[int, int], List[sqlite3.Row]]:
    prev_factory = conn.row_factory
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            """
            SELECT fixture_id, league_id, season, kickoff_utc, home_team, away_team, status
            FROM fixtures_results
            WHERE fixture_id < ?
            """,
            (SYNTHETIC_THRESHOLD,),
        ).fetchall()
    finally:
        conn.row_factory = prev_factory

    buckets: DefaultDict[Tuple[int, int], List[sqlite3.Row]] = defaultdict(list)
    for row in rows:
        buckets[(int(row["league_id"]), int(row["season"]))].append(row)
    return buckets


def _classify_unresolved(
    conn: sqlite3.Connection,
    unresolved_rows: Iterable[sqlite3.Row],
    canonical_buckets: DefaultDict[Tuple[int, int], List[sqlite3.Row]],
) -> Tuple[Counter, List[Tuple[sqlite3.Row, sqlite3.Row, int]]]:
    counts: Counter = Counter()
    mappings: List[Tuple[sqlite3.Row, sqlite3.Row, int]] = []

    for row in unresolved_rows:
        bucket = canonical_buckets[(int(row["league_id"]), int(row["season"]))]
        candidates: List[Tuple[int, sqlite3.Row]] = []
        for canonical in bucket:
            day_delta = _days_between(conn, canonical["kickoff_utc"], row["kickoff_utc"])
            if day_delta > 3:
                continue
            if _team_match(row["home_team"], canonical["home_team"]) and _team_match(
                row["away_team"], canonical["away_team"]
            ):
                candidates.append((day_delta, canonical))

        if not candidates:
            counts["no_candidate_within_3d"] += 1
            continue

        candidates.sort(key=lambda item: (item[0], int(item[1]["fixture_id"])))
        day_delta, canonical = candidates[0]
        mappings.append((row, canonical, day_delta))

        if int(row["league_id"]) == 140:
            counts["identity_collision_las_palmas_same_day"] += 1
        elif day_delta <= 1:
            counts["name_variant_same_day"] += 1
        else:
            counts["date_shift_2_3_days"] += 1
    return counts, mappings


def _print_counter(title: str, rows: Iterable[Tuple]) -> None:
    print(title)
    for row in rows:
        print(f"  {row}")
    print()


def run(db_path: Path) -> int:
    if not db_path.exists():
        print(f"db not found: {db_path}")
        return 2

    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        canonical_index = build_canonical_index(conn)
        resolved, unresolved = resolve_stale_mapping(conn, canonical_index)
        unresolved_rows = _load_unresolved_rows(conn)
        canonical_buckets = _bucket_canonical_rows(conn)
        class_counts, mappings = _classify_unresolved(conn, unresolved_rows, canonical_buckets)

        by_league = conn.execute(
            """
            SELECT league_id, COUNT(*)
            FROM fixtures_results
            WHERE fixture_id >= ?
            GROUP BY league_id
            ORDER BY COUNT(*) DESC, league_id
            """,
            (SYNTHETIC_THRESHOLD,),
        ).fetchall()
        by_season = conn.execute(
            """
            SELECT season, COUNT(*)
            FROM fixtures_results
            WHERE fixture_id >= ?
            GROUP BY season
            ORDER BY season
            """,
            (SYNTHETIC_THRESHOLD,),
        ).fetchall()
        by_status = conn.execute(
            """
            SELECT status, COUNT(*)
            FROM fixtures_results
            WHERE fixture_id >= ?
            GROUP BY status
            ORDER BY status
            """,
            (SYNTHETIC_THRESHOLD,),
        ).fetchall()
        by_league_season = conn.execute(
            """
            SELECT league_id, season, COUNT(*)
            FROM fixtures_results
            WHERE fixture_id >= ?
            GROUP BY league_id, season
            ORDER BY season, league_id
            """,
            (SYNTHETIC_THRESHOLD,),
        ).fetchall()

        home_eq_away = conn.execute(
            """
            SELECT fixture_id, league_id, season, kickoff_utc, home_team, away_team
            FROM fixtures_results
            WHERE fixture_id >= ?
              AND LOWER(TRIM(home_team)) = LOWER(TRIM(away_team))
            ORDER BY kickoff_utc
            """,
            (SYNTHETIC_THRESHOLD,),
        ).fetchall()

        stale_stats_rows = _scalar(
            conn,
            "SELECT COUNT(*) FROM fixture_statistics WHERE fixture_id >= ?",
            (SYNTHETIC_THRESHOLD,),
        )
        stale_stats_fixtures = _scalar(
            conn,
            "SELECT COUNT(DISTINCT fixture_id) FROM fixture_statistics WHERE fixture_id >= ?",
            (SYNTHETIC_THRESHOLD,),
        )
        empty_team_names = _scalar(
            conn,
            "SELECT COUNT(*) FROM fixture_statistics WHERE fixture_id >= ? AND TRIM(COALESCE(team_name,'')) = ''",
            (SYNTHETIC_THRESHOLD,),
        )
        placeholder_rows = _scalar(
            conn,
            """
            SELECT COUNT(*)
            FROM fixture_statistics
            WHERE fixture_id >= ?
              AND COALESCE(shots_on_goal, 0) = 0
              AND COALESCE(total_shots, 0) = 0
              AND COALESCE(ball_possession, 0) = 50.0
              AND COALESCE(expected_goals, 0) = 0.0
              AND corner_kicks IS NULL
              AND yellow_cards IS NULL
              AND red_cards IS NULL
              AND pass_accuracy IS NULL
              AND fouls IS NULL
            """,
            (SYNTHETIC_THRESHOLD,),
        )
        stats_by_league_season = conn.execute(
            """
            SELECT fr.league_id, fr.season, COUNT(DISTINCT fr.fixture_id), COUNT(fs.team_id)
            FROM fixtures_results fr
            JOIN fixture_statistics fs ON fs.fixture_id = fr.fixture_id
            WHERE fr.fixture_id >= ?
            GROUP BY fr.league_id, fr.season
            ORDER BY fr.league_id, fr.season
            """,
            (SYNTHETIC_THRESHOLD,),
        ).fetchall()
        stats_rows_per_fixture = conn.execute(
            """
            SELECT stat_rows, COUNT(*)
            FROM (
                SELECT fixture_id, COUNT(*) AS stat_rows
                FROM fixture_statistics
                WHERE fixture_id >= ?
                GROUP BY fixture_id
            )
            GROUP BY stat_rows
            ORDER BY stat_rows
            """,
            (SYNTHETIC_THRESHOLD,),
        ).fetchall()

        print("=" * 72)
        print("audit_unresolved_fixture_residue")
        print("=" * 72)
        print(f"db: {db_path}")
        print(f"stale fixtures_results:           {len(unresolved_rows)}")
        print(f"cleanup current resolved_total:   {len(resolved)}")
        print(f"cleanup current unresolved_total: {len(unresolved)}")
        print()

        _print_counter("distribution by league:", by_league)
        _print_counter("distribution by season:", by_season)
        _print_counter("distribution by league+season:", by_league_season)
        _print_counter("distribution by status:", by_status)

        print(f"home_team == away_team:           {len(home_eq_away)}")
        for row in home_eq_away[:5]:
            print(f"  {row}")
        print()

        print("classification:")
        print(
            f"  identity_collision_las_palmas_same_day: {class_counts['identity_collision_las_palmas_same_day']}"
        )
        print(f"  name_variant_same_day:                  {class_counts['name_variant_same_day']}")
        print(f"  date_shift_2_3_days:                    {class_counts['date_shift_2_3_days']}")
        print(f"  no_candidate_within_3d:                 {class_counts['no_candidate_within_3d']}")
        print()

        print("fixture_statistics residue:")
        print(f"  stale rows:                             {stale_stats_rows}")
        print(f"  distinct parent fixtures:               {stale_stats_fixtures}")
        print(f"  empty team_name rows:                   {empty_team_names}")
        print(f"  placeholder signature rows:             {placeholder_rows}")
        _print_counter("  stats by league+season:", stats_by_league_season)
        _print_counter("  stats rows per parent fixture:", stats_rows_per_fixture)

        print("sample canonical matches:")
        for row, canonical, day_delta in mappings[:12]:
            print(
                "  "
                f"{row['fixture_id']} {row['home_team']} vs {row['away_team']} "
                f"({row['kickoff_utc']}, {row['status']}) -> "
                f"{canonical['fixture_id']} {canonical['home_team']} vs {canonical['away_team']} "
                f"({canonical['kickoff_utc']}, {canonical['status']}), day_delta={day_delta}"
            )
        print()
        return 0
    finally:
        conn.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default=str(DEFAULT_DB), help="path to sqlite db")
    args = parser.parse_args()
    return run(Path(args.db))


if __name__ == "__main__":
    raise SystemExit(main())
