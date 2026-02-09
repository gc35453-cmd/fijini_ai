#!/usr/bin/env python3
"""
Compute market-based prematch value signals for Bundesliga (league_id=78, season=2025).

Baseline (reference bookmaker): Pinnacle (bookmaker_id=4)
Execution bookmaker: 1xBet (bookmaker_id=11)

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
EXEC_BOOKMAKER_NAME = "1xBet"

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
    bookmaker_ids: Tuple[int, int],
    bet_ids: Tuple[int, int],
) -> List[sqlite3.Row]:
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """
        SELECT snapshot_date, fixture_id, league_id, season,
               bookmaker_id, bookmaker_name,
               bet_id, bet_name,
               value, odd
        FROM odds_prematch
        WHERE snapshot_date = ?
          AND league_id = ?
          AND season = ?
          AND bookmaker_id IN (?, ?)
          AND bet_id IN (?, ?)
        """,
        (snapshot_date, league_id, season, bookmaker_ids[0], bookmaker_ids[1], bet_ids[0], bet_ids[1]),
    ).fetchall()
    return rows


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
) -> Dict[str, Any]:
    ensure_schema(conn)

    rows = fetch_odds_rows(
        conn=conn,
        snapshot_date=snapshot_date,
        league_id=league_id,
        season=season,
        bookmaker_ids=(baseline_book_id, exec_book_id),
        bet_ids=(5, 8),
    )

    odds_map: Dict[Tuple[int, int, int, str], float] = {}
    fixture_ids: List[int] = []
    for r in rows:
        fid = int(r["fixture_id"])
        fixture_ids.append(fid)
        odds_map[(fid, int(r["bookmaker_id"]), int(r["bet_id"]), str(r["value"]))] = float(r["odd"])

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

            odd_ref_a = odds_map.get((fid, baseline_book_id, m.bet_id, a_sel))
            odd_ref_b = odds_map.get((fid, baseline_book_id, m.bet_id, b_sel))
            odd_exec_a = odds_map.get((fid, exec_book_id, m.bet_id, a_sel))
            odd_exec_b = odds_map.get((fid, exec_book_id, m.bet_id, b_sel))

            exec_pairs = [(a_sel, odd_exec_a, odd_ref_a), (b_sel, odd_exec_b, odd_ref_b)]

            p_ref_a = implied_prob(odd_ref_a) if odd_ref_a is not None else None
            p_ref_b = implied_prob(odd_ref_b) if odd_ref_b is not None else None
            baseline_complete = (p_ref_a is not None) and (p_ref_b is not None)

            p_novig_a = p_novig_b = None
            if baseline_complete:
                p_novig_a, p_novig_b = compute_no_vig_two_way(float(p_ref_a), float(p_ref_b))

            for sel, odd_exec, odd_ref in exec_pairs:
                if odd_exec is None:
                    continue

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
                        baseline_book_id, BASELINE_BOOKMAKER_NAME, exec_book_id, EXEC_BOOKMAKER_NAME,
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
    args = ap.parse_args()

    with sqlite3.connect(args.db) as conn:
        snapshot = args.snapshot_date or get_latest_snapshot_date(conn)
        if not snapshot:
            raise SystemExit("No snapshot_date found in odds_prematch.")
        summary = compute_and_upsert(conn, snapshot_date=snapshot)
        print("summary " + " ".join(f"{k}={v}" for k, v in summary.items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
