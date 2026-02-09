#!/usr/bin/env python3
"""
Compute market-based prematch value signals for Bundesliga (league_id=78, season=2025).

Baseline (reference bookmaker): Pinnacle (bookmaker_id=4)
Execution bookmakers: one or more bookmaker IDs (default: 1xBet bookmaker_id=11).
For each (fixture_id, market_id, selection), the script picks the best executable odd
(MAX odd) across the configured execution bookmakers. Ties are broken by smaller
bookmaker_id to keep deterministic selection.

Markets:
  - bet_id=5  Goals Over/Under   selections: "Over 2.5", "Under 2.5"
  - bet_id=8  Both Teams Score   selections: "Yes", "No"

Outputs are upserted into SQLite table prematch_value_signals.
This does NOT use the ML model yet; it creates an auditable "market vs market" baseline.
"""

from __future__ import annotations

import argparse
import os
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple


BASELINE_BOOKMAKER_ID = 4
BASELINE_BOOKMAKER_NAME = "Pinnacle"
EXEC_BOOKMAKER_ID = 11
DEFAULT_EXEC_BOOKMAKER_IDS = (EXEC_BOOKMAKER_ID,)

LEAGUE_ID = 78
SEASON = 2025


@dataclass(frozen=True)
class MarketSpec:
    bet_id: int
    bet_name: str
    selections: Tuple[str, str]


MARKETS: Tuple[MarketSpec, ...] = (
    MarketSpec(bet_id=5, bet_name="Goals Over/Under", selections=("Over 2.5", "Under 2.5")),
    MarketSpec(bet_id=8, bet_name="Both Teams Score", selections=("Yes", "No")),
)


def utc_now_z() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def ensure_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS prematch_value_signals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            snapshot_date TEXT NOT NULL,
            fixture_id INTEGER NOT NULL,
            league_id INTEGER NOT NULL,
            season INTEGER NOT NULL,
            kickoff_utc TEXT,
            home_team TEXT,
            away_team TEXT,
            status TEXT,
            goals_home INTEGER,
            goals_away INTEGER,

            market_id INTEGER NOT NULL,
            market_name TEXT NOT NULL,
            selection TEXT NOT NULL,

            bookmaker_ref_id INTEGER NOT NULL,
            bookmaker_ref_name TEXT NOT NULL,
            bookmaker_exec_id INTEGER NOT NULL,
            bookmaker_exec_name TEXT NOT NULL,

            odd_ref REAL,
            odd_exec REAL NOT NULL,

            p_ref_raw REAL,
            p_ref_novig REAL,
            fair_odds REAL,
            edge REAL,
            ev_market REAL,

            outcome INTEGER,
            computed_at_utc TEXT NOT NULL,
            note TEXT,

            UNIQUE(snapshot_date, fixture_id, market_id, selection, bookmaker_ref_id, bookmaker_exec_id)
        );
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_pvs_fixture_id ON prematch_value_signals (fixture_id);")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_pvs_snapshot_date ON prematch_value_signals (snapshot_date);")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_pvs_market_id ON prematch_value_signals (market_id);")
    conn.commit()


def get_latest_snapshot_date(conn: sqlite3.Connection) -> Optional[str]:
    row = conn.execute("SELECT MAX(snapshot_date) FROM odds_prematch").fetchone()
    return row[0] if row and row[0] else None


def fetch_fixture_meta(conn: sqlite3.Connection, fixture_ids: Iterable[int]) -> Dict[int, Dict[str, Any]]:
    ids = list({int(x) for x in fixture_ids})
    if not ids:
        return {}

    placeholders = ",".join(["?"] * len(ids))
    rows = conn.execute(
        f"""
        SELECT fixture_id, league_id, season, kickoff_utc, home_team, away_team, status, goals_home, goals_away
        FROM fixtures_results
        WHERE fixture_id IN ({placeholders})
        """,
        ids,
    ).fetchall()

    out: Dict[int, Dict[str, Any]] = {}
    for r in rows:
        out[int(r[0])] = {
            "fixture_id": int(r[0]),
            "league_id": int(r[1]),
            "season": int(r[2]),
            "kickoff_utc": r[3],
            "home_team": r[4],
            "away_team": r[5],
            "status": r[6],
            "goals_home": r[7],
            "goals_away": r[8],
        }
    return out


def fetch_odds_rows(
    conn: sqlite3.Connection,
    snapshot_date: str,
    league_id: int,
    season: int,
    bookmaker_ids: Iterable[int],
    bet_ids: Iterable[int],
) -> List[sqlite3.Row]:
    bookmaker_ids_list = [int(x) for x in bookmaker_ids]
    bet_ids_list = [int(x) for x in bet_ids]
    if not bookmaker_ids_list or not bet_ids_list:
        return []

    book_placeholders = ",".join(["?"] * len(bookmaker_ids_list))
    bet_placeholders = ",".join(["?"] * len(bet_ids_list))

    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        f"""
        SELECT snapshot_date, fixture_id, league_id, season,
               bookmaker_id, bookmaker_name,
               bet_id, bet_name,
               value, odd
        FROM odds_prematch
        WHERE snapshot_date = ?
          AND league_id = ?
          AND season = ?
          AND bookmaker_id IN ({book_placeholders})
          AND bet_id IN ({bet_placeholders})
        """,
        [snapshot_date, league_id, season, *bookmaker_ids_list, *bet_ids_list],
    ).fetchall()
    return rows


def parse_bookmaker_ids(raw: str) -> Tuple[int, ...]:
    ids: List[int] = []
    seen = set()
    for token in (raw or "").split(","):
        token = token.strip()
        if not token:
            continue
        value = int(token)
        if value <= 0:
            raise ValueError("Bookmaker IDs must be positive integers.")
        if value in seen:
            continue
        ids.append(value)
        seen.add(value)
    if not ids:
        raise ValueError("At least one execution bookmaker ID is required.")
    return tuple(ids)


def implied_prob(odd: float) -> Optional[float]:
    if odd is None:
        return None
    try:
        o = float(odd)
    except (TypeError, ValueError):
        return None
    if o <= 1.0:
        return None
    return 1.0 / o


def compute_no_vig_two_way(p_a: float, p_b: float) -> Tuple[float, float]:
    s = p_a + p_b
    if s <= 0:
        return (0.0, 0.0)
    return (p_a / s, p_b / s)


def outcome_for_selection(
    market_id: int,
    selection: str,
    goals_home: Optional[int],
    goals_away: Optional[int],
    status: Optional[str],
) -> Optional[int]:
    if status != "FT":
        return None
    if goals_home is None or goals_away is None:
        return None

    total = int(goals_home) + int(goals_away)
    btts = (int(goals_home) > 0) and (int(goals_away) > 0)

    if market_id == 5:
        if selection == "Over 2.5":
            return 1 if total >= 3 else 0
        if selection == "Under 2.5":
            return 1 if total <= 2 else 0
        return None
    if market_id == 8:
        if selection == "Yes":
            return 1 if btts else 0
        if selection == "No":
            return 1 if not btts else 0
        return None
    return None


def compute_and_upsert(
    conn: sqlite3.Connection,
    snapshot_date: str,
    league_id: int = LEAGUE_ID,
    season: int = SEASON,
    baseline_book_id: int = BASELINE_BOOKMAKER_ID,
    exec_book_id: int = EXEC_BOOKMAKER_ID,
    exec_book_ids: Optional[Iterable[int]] = None,
) -> Dict[str, Any]:
    ensure_schema(conn)
    exec_ids = tuple(int(x) for x in exec_book_ids) if exec_book_ids is not None else (int(exec_book_id),)
    if not exec_ids:
        raise ValueError("At least one execution bookmaker ID is required.")
    exec_id_set = set(exec_ids)

    rows = fetch_odds_rows(
        conn=conn,
        snapshot_date=snapshot_date,
        league_id=league_id,
        season=season,
        bookmaker_ids=(baseline_book_id, *exec_ids),
        bet_ids=(5, 8),
    )

    baseline_odds: Dict[Tuple[int, int, str], float] = {}
    best_exec_odds: Dict[Tuple[int, int, str], Tuple[float, int, str]] = {}
    fixture_ids: List[int] = []
    for r in rows:
        fid = int(r["fixture_id"])
        fixture_ids.append(fid)
        bookmaker_id = int(r["bookmaker_id"])
        bet_id = int(r["bet_id"])
        value = str(r["value"])
        odd = float(r["odd"])
        bookmaker_name = str(r["bookmaker_name"])

        key = (fid, bet_id, value)
        if bookmaker_id == baseline_book_id:
            baseline_odds[key] = odd

        if bookmaker_id in exec_id_set:
            prev = best_exec_odds.get(key)
            if prev is None or odd > prev[0] or (odd == prev[0] and bookmaker_id < prev[1]):
                best_exec_odds[key] = (odd, bookmaker_id, bookmaker_name)

    fixture_meta = fetch_fixture_meta(conn, fixture_ids)

    computed_at = utc_now_z()
    upserts = 0

    for fid in sorted(set(fixture_ids)):
        meta = fixture_meta.get(fid, {})

        kickoff_utc = meta.get("kickoff_utc")
        home_team = meta.get("home_team")
        away_team = meta.get("away_team")
        status = meta.get("status")
        goals_home = meta.get("goals_home")
        goals_away = meta.get("goals_away")

        for m in MARKETS:
            a_sel, b_sel = m.selections

            odd_ref_a = baseline_odds.get((fid, m.bet_id, a_sel))
            odd_ref_b = baseline_odds.get((fid, m.bet_id, b_sel))
            exec_a = best_exec_odds.get((fid, m.bet_id, a_sel))
            exec_b = best_exec_odds.get((fid, m.bet_id, b_sel))
            exec_pairs = [(a_sel, exec_a, odd_ref_a), (b_sel, exec_b, odd_ref_b)]

            p_ref_a = implied_prob(odd_ref_a) if odd_ref_a is not None else None
            p_ref_b = implied_prob(odd_ref_b) if odd_ref_b is not None else None
            baseline_complete = (p_ref_a is not None) and (p_ref_b is not None)

            p_novig_a = p_novig_b = None
            if baseline_complete:
                p_novig_a, p_novig_b = compute_no_vig_two_way(float(p_ref_a), float(p_ref_b))

            for sel, exec_candidate, odd_ref in exec_pairs:
                if exec_candidate is None:
                    continue
                odd_exec, exec_bm_id, exec_bm_name = exec_candidate

                p_raw = implied_prob(odd_ref) if odd_ref is not None else None
                p_novig = None
                if baseline_complete:
                    p_novig = float(p_novig_a) if sel == a_sel else float(p_novig_b)

                fair_odds = (1.0 / p_novig) if (p_novig is not None and p_novig > 0) else None
                edge = (float(odd_exec) / float(fair_odds) - 1.0) if fair_odds is not None else None
                ev_market = (float(p_novig) * float(odd_exec) - 1.0) if p_novig is not None else None

                note = None
                if not baseline_complete:
                    note = f"missing baseline odds for no-vig (bookmaker_id={baseline_book_id})"

                outc = outcome_for_selection(
                    market_id=m.bet_id,
                    selection=sel,
                    goals_home=goals_home,
                    goals_away=goals_away,
                    status=status,
                )

                conn.execute(
                    """
                    INSERT INTO prematch_value_signals (
                        snapshot_date, fixture_id, league_id, season,
                        kickoff_utc, home_team, away_team, status, goals_home, goals_away,
                        market_id, market_name, selection,
                        bookmaker_ref_id, bookmaker_ref_name, bookmaker_exec_id, bookmaker_exec_name,
                        odd_ref, odd_exec,
                        p_ref_raw, p_ref_novig, fair_odds, edge, ev_market,
                        outcome, computed_at_utc, note
                    ) VALUES (
                        ?, ?, ?, ?,
                        ?, ?, ?, ?, ?, ?,
                        ?, ?, ?,
                        ?, ?, ?, ?,
                        ?, ?,
                        ?, ?, ?, ?, ?,
                        ?, ?, ?
                    )
                    ON CONFLICT(snapshot_date, fixture_id, market_id, selection, bookmaker_ref_id, bookmaker_exec_id)
                    DO UPDATE SET
                        kickoff_utc=excluded.kickoff_utc,
                        home_team=excluded.home_team,
                        away_team=excluded.away_team,
                        status=excluded.status,
                        goals_home=excluded.goals_home,
                        goals_away=excluded.goals_away,
                        odd_ref=excluded.odd_ref,
                        odd_exec=excluded.odd_exec,
                        p_ref_raw=excluded.p_ref_raw,
                        p_ref_novig=excluded.p_ref_novig,
                        fair_odds=excluded.fair_odds,
                        edge=excluded.edge,
                        ev_market=excluded.ev_market,
                        outcome=excluded.outcome,
                        computed_at_utc=excluded.computed_at_utc,
                        note=excluded.note
                    """,
                    (
                        snapshot_date, fid, league_id, season,
                        kickoff_utc, home_team, away_team, status, goals_home, goals_away,
                        m.bet_id, m.bet_name, sel,
                        baseline_book_id, BASELINE_BOOKMAKER_NAME, exec_bm_id, exec_bm_name,
                        odd_ref, odd_exec,
                        p_raw, p_novig, fair_odds, edge, ev_market,
                        outc, computed_at, note,
                    ),
                )
                upserts += 1

    conn.commit()
    return {
        "snapshot_date": snapshot_date,
        "fixtures_seen": len(set(fixture_ids)),
        "rows_upserted": upserts,
        "computed_at_utc": computed_at,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=os.getenv("DATABASE_PATH", "database/fijini.db"))
    ap.add_argument("--snapshot-date", default=None)
    ap.add_argument(
        "--exec-bookmaker-ids",
        default=os.getenv("EXEC_BOOKMAKER_IDS", ",".join(str(x) for x in DEFAULT_EXEC_BOOKMAKER_IDS)),
        help='Comma-separated execution bookmaker IDs (example: "11,8,2").',
    )
    args = ap.parse_args()
    exec_book_ids = parse_bookmaker_ids(args.exec_bookmaker_ids)

    with sqlite3.connect(args.db) as conn:
        snapshot = args.snapshot_date or get_latest_snapshot_date(conn)
        if not snapshot:
            raise SystemExit("No snapshot_date found in odds_prematch.")
        summary = compute_and_upsert(conn, snapshot_date=snapshot, exec_book_ids=exec_book_ids)
        print("summary " + " ".join(f"{k}={v}" for k, v in summary.items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
