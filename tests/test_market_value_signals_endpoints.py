from pathlib import Path
import sqlite3
import sys
from typing import Optional

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.append(str(BASE_DIR))

from backend.routers import market  # noqa: E402


def _create_market_signals_db(
    db_path: Path,
    snapshot_a: str = "2026-02-07",
    snapshot_b: Optional[str] = None,
) -> None:
    snapshot_b = snapshot_a if snapshot_b is None else snapshot_b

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
            );
            """
        )

        conn.executemany(
            """
            INSERT INTO prematch_value_signals (
                snapshot_date, fixture_id, league_id, season,
                kickoff_utc, home_team, away_team, status, goals_home, goals_away,
                market_id, market_name, selection,
                bookmaker_ref_id, bookmaker_ref_name, bookmaker_exec_id, bookmaker_exec_name,
                odd_ref, odd_exec, p_ref_raw, p_ref_novig, fair_odds, edge, ev_market,
                outcome, note
            ) VALUES (
                ?, ?, ?, ?,
                ?, ?, ?, ?, ?, ?,
                ?, ?, ?,
                ?, ?, ?, ?,
                ?, ?, ?, ?, ?, ?, ?,
                ?, ?
            )
            """,
            [
                (
                    snapshot_a,
                    1001,
                    78,
                    2025,
                    "2026-02-07T20:30:00+00:00",
                    "Team A",
                    "Team B",
                    "FT",
                    2,
                    1,
                    5,
                    "Goals Over/Under",
                    "Over 2.5",
                    4,
                    "Pinnacle",
                    11,
                    "1xBet",
                    1.88,
                    1.95,
                    0.5319,
                    0.5200,
                    1.9231,
                    0.0140,
                    0.0140,
                    1,
                    None,
                ),
                (
                    snapshot_b,
                    1002,
                    78,
                    2025,
                    "2026-02-07T18:30:00+00:00",
                    "Team C",
                    "Team D",
                    "NS",
                    None,
                    None,
                    8,
                    "Both Teams Score",
                    "Yes",
                    4,
                    "Pinnacle",
                    11,
                    "1xBet",
                    1.70,
                    1.80,
                    0.5882,
                    None,
                    None,
                    None,
                    None,
                    None,
                    "missing baseline odds for no-vig (bookmaker_id=4)",
                ),
            ],
        )
        conn.commit()


def test_value_signals_default_returns_only_complete_baseline(tmp_path, monkeypatch):
    db_path = tmp_path / "value_signals_default.db"
    _create_market_signals_db(db_path)
    monkeypatch.setenv("DATABASE_PATH", str(db_path))

    data = market.list_value_signals(
        snapshot_date=None,
        market_id=None,
        min_edge=0.0,
        min_ev=0.0,
        only_complete_baseline=True,
        include_incomplete=False,
        limit=200,
        offset=0,
    )
    assert data["snapshot_date_used"] == "2026-02-07"
    assert data["count"] == 1
    assert len(data["items"]) == 1

    item = data["items"][0]
    assert item["fixture_id"] == 1001
    assert item["market_id"] == 5
    assert item["p_ref_novig"] is not None


def test_value_signals_only_complete_false_without_include_incomplete_excludes_null_rows(tmp_path, monkeypatch):
    db_path = tmp_path / "value_signals_all_rows.db"
    _create_market_signals_db(db_path)
    monkeypatch.setenv("DATABASE_PATH", str(db_path))

    data = market.list_value_signals(
        snapshot_date=None,
        market_id=None,
        min_edge=0.0,
        min_ev=0.0,
        only_complete_baseline=False,
        include_incomplete=False,
        limit=200,
        offset=0,
    )
    assert data["snapshot_date_used"] == "2026-02-07"
    assert data["count"] == 1
    assert len(data["items"]) == 1
    assert data["items"][0]["fixture_id"] == 1001


def test_value_signals_include_incomplete_true_returns_null_edge_rows(tmp_path, monkeypatch):
    db_path = tmp_path / "value_signals_include_incomplete.db"
    _create_market_signals_db(db_path)
    monkeypatch.setenv("DATABASE_PATH", str(db_path))

    data = market.list_value_signals(
        snapshot_date=None,
        market_id=None,
        min_edge=-1.0,
        min_ev=-1.0,
        only_complete_baseline=False,
        include_incomplete=True,
        limit=200,
        offset=0,
    )
    assert data["snapshot_date_used"] == "2026-02-07"
    assert data["count"] == 2
    assert any(item["edge"] is None for item in data["items"])
    null_edge_items = [item for item in data["items"] if item["edge"] is None]
    assert len(null_edge_items) >= 1
    assert any("missing baseline odds" in (item.get("note") or "") for item in null_edge_items)


def test_value_signals_only_complete_true_ignores_include_incomplete(tmp_path, monkeypatch):
    db_path = tmp_path / "value_signals_only_complete_true.db"
    _create_market_signals_db(db_path)
    monkeypatch.setenv("DATABASE_PATH", str(db_path))

    data = market.list_value_signals(
        snapshot_date=None,
        market_id=None,
        min_edge=-1.0,
        min_ev=-1.0,
        only_complete_baseline=True,
        include_incomplete=True,
        limit=200,
        offset=0,
    )
    assert data["count"] == 1
    assert all(item["edge"] is not None for item in data["items"])


def test_value_signals_market_id_filter(tmp_path, monkeypatch):
    db_path = tmp_path / "value_signals_market_filter.db"
    _create_market_signals_db(db_path)
    monkeypatch.setenv("DATABASE_PATH", str(db_path))

    data = market.list_value_signals(
        snapshot_date=None,
        market_id=8,
        min_edge=-1.0,
        min_ev=-1.0,
        only_complete_baseline=False,
        include_incomplete=True,
        limit=200,
        offset=0,
    )
    assert data["count"] == 1
    assert len(data["items"]) == 1
    assert data["items"][0]["fixture_id"] == 1002
    assert data["items"][0]["market_id"] == 8


def test_value_signals_snapshot_date_defaults_to_max(tmp_path, monkeypatch):
    db_path = tmp_path / "value_signals_max_snapshot.db"
    _create_market_signals_db(db_path, snapshot_a="2026-02-08", snapshot_b="2026-02-07")
    monkeypatch.setenv("DATABASE_PATH", str(db_path))

    data = market.list_value_signals(
        snapshot_date=None,
        market_id=None,
        min_edge=0.0,
        min_ev=0.0,
        only_complete_baseline=False,
        include_incomplete=False,
        limit=200,
        offset=0,
    )
    assert data["snapshot_date_used"] == "2026-02-08"
    assert data["count"] == 1
    assert data["items"][0]["fixture_id"] == 1001
