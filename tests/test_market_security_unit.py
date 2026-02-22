from pathlib import Path
import sqlite3
import sys

import pytest
from fastapi import HTTPException

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.append(str(BASE_DIR))

from backend import database  # noqa: E402
from backend.deps.auth import get_current_user  # noqa: E402
from backend.routers import market  # noqa: E402


def _create_market_db(db_path: Path) -> None:
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE prematch_value_signals (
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
                note TEXT
            )
            """
        )
        conn.execute(
            """
            INSERT INTO prematch_value_signals (
                snapshot_date, fixture_id, league_id, season,
                kickoff_utc, home_team, away_team, status, goals_home, goals_away,
                market_id, market_name, selection,
                bookmaker_ref_id, bookmaker_ref_name, bookmaker_exec_id, bookmaker_exec_name,
                odd_ref, odd_exec, p_ref_raw, p_ref_novig, fair_odds, edge, ev_market,
                outcome, note
            ) VALUES (
                '2026-02-09', 9101, 78, 2025,
                '2026-02-09T20:30:00+00:00', 'Team A', 'Team B', 'NS', NULL, NULL,
                5, 'Goals Over/Under', 'Over 2.5',
                4, 'Pinnacle', 11, '1xBet',
                1.88, 1.95, 0.5319, 0.5200, 1.9231, 0.0140, 0.0140,
                NULL, NULL
            )
            """
        )
        conn.commit()


def test_market_router_requires_authenticated_user():
    dependency_calls = {dep.dependency for dep in market.router.dependencies}
    assert get_current_user in dependency_calls


def test_market_database_path_defaults_to_backend_database_path(monkeypatch):
    monkeypatch.delenv("DATABASE_PATH", raising=False)
    assert market._get_database_path() == database.DATABASE_PATH


def test_market_value_signals_rejects_missing_database_path(monkeypatch, tmp_path):
    missing_path = tmp_path / "missing_market.db"
    monkeypatch.setenv("DATABASE_PATH", str(missing_path))

    with pytest.raises(HTTPException) as exc_info:
        market.list_value_signals(
            snapshot_date=None,
            market_id=None,
            min_edge=0.0,
            min_ev=0.0,
            only_complete_baseline=True,
            include_incomplete=False,
            limit=10,
            offset=0,
        )

    assert exc_info.value.status_code == 503
    assert "Refusing to create a new SQLite file." in str(exc_info.value.detail)


def test_market_value_signals_sanitizes_operational_error(monkeypatch, tmp_path):
    db_path = tmp_path / "market_signals.db"
    _create_market_db(db_path)
    monkeypatch.setenv("DATABASE_PATH", str(db_path))

    def _broken_connect(*args, **kwargs):
        raise sqlite3.OperationalError("sensitive sqlite detail")

    monkeypatch.setattr(market.sqlite3, "connect", _broken_connect)

    with pytest.raises(HTTPException) as exc_info:
        market.list_value_signals(
            snapshot_date=None,
            market_id=None,
            min_edge=0.0,
            min_ev=0.0,
            only_complete_baseline=True,
            include_incomplete=False,
            limit=10,
            offset=0,
        )

    assert exc_info.value.status_code == 500
    assert exc_info.value.detail == "Database error while reading signals"
    assert "sensitive" not in str(exc_info.value.detail).lower()
