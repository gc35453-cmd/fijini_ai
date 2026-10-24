from __future__ import annotations

import sqlite3

from backend.routers.papertrade import (
    papertrade_confirm_bet,
    papertrade_pending_execution,
    papertrade_skip_bet,
)
from scripts.papertrade_value_signals import ensure_paper_bets_schema


def _create_router_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS fixtures_results (
            fixture_id INTEGER PRIMARY KEY,
            home_team TEXT,
            away_team TEXT,
            kickoff_utc TEXT,
            status TEXT
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS odds_snapshots (
            id INTEGER PRIMARY KEY,
            fixture_id INTEGER NOT NULL,
            market_id INTEGER NOT NULL,
            bookmaker_id INTEGER NOT NULL,
            captured_at_utc TEXT NOT NULL
        )
        """
    )
    ensure_paper_bets_schema(conn)
    conn.commit()


def test_pending_execution_router_uses_real_schema_and_confirm_skip_flow(tmp_path, monkeypatch):
    db_path = tmp_path / "papertrade_router.db"
    monkeypatch.setenv("DATABASE_PATH", str(db_path))

    with sqlite3.connect(str(db_path)) as conn:
        _create_router_schema(conn)
        conn.execute(
            """
            INSERT INTO fixtures_results (fixture_id, home_team, away_team, kickoff_utc, status)
            VALUES
                (9001, 'Team A', 'Team B', '2026-04-05T15:30:00Z', 'NS'),
                (9002, 'Team C', 'Team D', '2026-04-05T18:00:00Z', 'NS')
            """
        )
        conn.execute(
            """
            INSERT INTO odds_snapshots (fixture_id, market_id, bookmaker_id, captured_at_utc)
            VALUES
                (9001, 5, 11, '2026-04-05T09:30:00Z'),
                (9002, 5, 11, '2026-04-05T09:45:00Z')
            """
        )
        conn.execute(
            """
            INSERT INTO paper_bets (
                id, snapshot_date, fixture_id, market_id, market_name, selection,
                bookmaker_exec_id, bookmaker_exec_name, odd_exec, picked_at_utc,
                execution_status
            )
            VALUES
                (1, '2026-04-05', 9001, 5, 'Goals Over/Under', 'Over 2.5', 11, '1xBet', 2.05, '2026-04-05T10:00:00Z', 'pending_execution'),
                (2, '2026-04-05', 9002, 5, 'Goals Over/Under', 'Over 2.5', 11, '1xBet', 2.10, '2026-04-05T10:05:00Z', 'pending_execution')
            """
        )
        conn.commit()

    pending = papertrade_pending_execution()
    assert [item["id"] for item in pending] == [1, 2]
    assert pending[0]["picked_at_utc"] == "2026-04-05T10:00:00Z"
    assert pending[0]["created_at_utc"] == "2026-04-05T10:00:00Z"

    confirm_result = papertrade_confirm_bet(1, executed_odds=2.25)
    assert confirm_result == {"bet_id": 1, "execution_status": "executed", "executed_odds": 2.25}

    skip_result = papertrade_skip_bet(2)
    assert skip_result == {"bet_id": 2, "execution_status": "skipped"}

    with sqlite3.connect(str(db_path)) as conn:
        row_confirmed = conn.execute(
            "SELECT execution_status, executed_odds FROM paper_bets WHERE id = 1"
        ).fetchone()
        row_skipped = conn.execute(
            "SELECT execution_status, executed_odds FROM paper_bets WHERE id = 2"
        ).fetchone()

    assert row_confirmed == ("executed", 2.25)
    assert row_skipped == ("skipped", None)
