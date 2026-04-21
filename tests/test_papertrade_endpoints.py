from pathlib import Path
import sqlite3
import sys

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.append(str(BASE_DIR))

from backend.routers import papertrade  # noqa: E402


def _create_base_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE prematch_value_signals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            snapshot_date TEXT NOT NULL,
            fixture_id INTEGER NOT NULL,
            market_id INTEGER NOT NULL,
            market_name TEXT NOT NULL,
            selection TEXT NOT NULL,
            bookmaker_exec_id INTEGER NOT NULL,
            bookmaker_exec_name TEXT NOT NULL,
            odd_exec REAL NOT NULL,
            fair_odds REAL,
            edge REAL,
            ev_market REAL,
            kickoff_utc TEXT,
            status TEXT,
            p_ref_novig REAL,
            note TEXT
        );
        """
    )
    conn.execute(
        """
        CREATE TABLE fixtures_results (
            fixture_id INTEGER PRIMARY KEY,
            home_team TEXT,
            away_team TEXT,
            home_team_logo TEXT,
            away_team_logo TEXT,
            league_id INTEGER,
            season INTEGER,
            status TEXT NOT NULL,
            goals_home INTEGER,
            goals_away INTEGER,
            kickoff_utc TEXT
        );
        """
    )
    conn.commit()


def _insert_signal(
    conn: sqlite3.Connection,
    snapshot_date: str,
    fixture_id: int,
    market_id: int,
    market_name: str,
    selection: str,
    odd_exec: float,
    edge: float | None,
    ev_market: float | None,
    p_ref_novig: float | None,
    note: str | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO prematch_value_signals (
            snapshot_date, fixture_id, market_id, market_name, selection,
            bookmaker_exec_id, bookmaker_exec_name, odd_exec,
            fair_odds, edge, ev_market, kickoff_utc, status, p_ref_novig, note
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            snapshot_date,
            fixture_id,
            market_id,
            market_name,
            selection,
            11,
            "1xBet",
            odd_exec,
            2.0,
            edge,
            ev_market,
            "2026-02-07T15:30:00+00:00",
            "NS",
            p_ref_novig,
            note,
        ),
    )


def test_papertrade_pick_is_idempotent_and_counts_rows(tmp_path, monkeypatch):
    db_path = tmp_path / "papertrade_pick.db"
    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    # Disable small-bankroll market filter so all markets are eligible
    monkeypatch.setattr("backend.papertrade_scope.SMALL_BANKROLL_THRESHOLD_EUR", 0.0)
    # M5 is in PICK_EXCLUDED_MARKET_IDS; this test uses M5 as an arbitrary
    # signal for the pick-idempotency check. Restore to (31,) to preserve intent.
    monkeypatch.setattr(
        "scripts.papertrade_value_signals.PICK_EXCLUDED_MARKET_IDS", (31,)
    )

    with sqlite3.connect(db_path) as conn:
        _create_base_schema(conn)
        conn.executemany(
            """
            INSERT INTO fixtures_results (fixture_id, status, goals_home, goals_away, kickoff_utc)
            VALUES (?, ?, ?, ?, ?)
            """,
            [
                (5001, "NS", None, None, "2026-02-07T15:30:00+00:00"),
                (5002, "NS", None, None, "2026-02-07T17:30:00+00:00"),
                (5003, "NS", None, None, "2026-02-07T19:30:00+00:00"),
            ],
        )
        _insert_signal(conn, "2026-02-07", 5001, 5, "Goals Over/Under", "Over 2.5", 2.0, 0.10, 0.12, 0.52)
        _insert_signal(conn, "2026-02-07", 5002, 8, "Both Teams Score", "Yes", 1.8, 0.08, 0.10, 0.56)
        _insert_signal(
            conn,
            "2026-02-07",
            5003,
            8,
            "Both Teams Score",
            "No",
            1.95,
            None,
            None,
            None,
            "missing baseline odds for no-vig (bookmaker_id=4)",
        )
        conn.commit()

    payload = papertrade.PickRequest(
        snapshot_date="2026-02-07",
        min_edge=0,
        min_ev=0,
        only_complete_baseline=False,
        include_incomplete=True,
        limit=10,
    )
    out1 = papertrade.papertrade_pick(payload)
    assert out1["snapshot_date_used"] == "2026-02-07"
    assert out1["candidates_seen"] == 3
    assert out1["skipped_incomplete"] == 1
    assert out1["picked_rows_inserted"] == 2
    assert out1["skipped_existing"] == 0

    out2 = papertrade.papertrade_pick(payload)
    assert out2["picked_rows_inserted"] == 0
    assert out2.get("skipped_active_exposure", 0) + out2["skipped_existing"] > 0

    with sqlite3.connect(db_path) as conn:
        total = conn.execute("SELECT COUNT(*) FROM paper_bets").fetchone()[0]
        assert total == 2


def test_papertrade_pick_includes_market_45_candidates(tmp_path, monkeypatch):
    """Market 45 (Corners) is now active for picks with dedicated ML models."""
    db_path = tmp_path / "papertrade_pick_includes_45.db"
    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    monkeypatch.setattr("backend.papertrade_scope.SMALL_BANKROLL_THRESHOLD_EUR", 0.0)

    snapshot = "2026-02-07"
    with sqlite3.connect(db_path) as conn:
        _create_base_schema(conn)
        conn.executemany(
            """
            INSERT INTO fixtures_results (fixture_id, status, goals_home, goals_away, kickoff_utc)
            VALUES (?, ?, ?, ?, ?)
            """,
            [
                (5051, "NS", None, None, "2026-02-07T15:30:00+00:00"),
                (5052, "NS", None, None, "2026-02-07T17:30:00+00:00"),
            ],
        )
        _insert_signal(conn, snapshot, 5051, 45, "Corners Over/Under", "Over 9.5", 2.05, 0.18, 0.22, 0.49)
        _insert_signal(conn, snapshot, 5052, 8, "Both Teams Score", "Yes", 1.86, 0.08, 0.10, 0.55)
        conn.commit()

    out_all = papertrade.papertrade_pick(
        papertrade.PickRequest(
            snapshot_date=snapshot,
            min_edge=0.0,
            min_ev=0.0,
            only_complete_baseline=True,
            include_incomplete=False,
            limit=10,
        )
    )
    assert out_all["picked_rows_inserted"] == 2

    with sqlite3.connect(db_path) as conn:
        picked_market_ids = sorted(
            int(row[0])
            for row in conn.execute(
                "SELECT market_id FROM paper_bets ORDER BY id ASC"
            ).fetchall()
        )

    assert picked_market_ids == [8, 45]


def test_papertrade_settle_updates_result_and_roi(tmp_path, monkeypatch):
    db_path = tmp_path / "papertrade_settle.db"
    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    monkeypatch.setattr("backend.papertrade_scope.SMALL_BANKROLL_THRESHOLD_EUR", 0.0)
    # M5 is in PICK_EXCLUDED_MARKET_IDS; this test uses M5 as an arbitrary
    # signal for settle/result logic. Restore to (31,) to preserve intent.
    monkeypatch.setattr(
        "scripts.papertrade_value_signals.PICK_EXCLUDED_MARKET_IDS", (31,)
    )

    with sqlite3.connect(db_path) as conn:
        _create_base_schema(conn)
        conn.executemany(
            """
            INSERT INTO fixtures_results (fixture_id, status, goals_home, goals_away, kickoff_utc)
            VALUES (?, ?, ?, ?, ?)
            """,
            [
                (5101, "FT", 2, 1, "2026-02-07T15:30:00+00:00"),
                (5102, "FT", 1, 0, "2026-02-07T17:30:00+00:00"),
            ],
        )
        _insert_signal(conn, "2026-02-07", 5101, 5, "Goals Over/Under", "Over 2.5", 2.00, 0.12, 0.13, 0.50)
        _insert_signal(conn, "2026-02-07", 5102, 8, "Both Teams Score", "Yes", 1.90, 0.07, 0.05, 0.58)
        conn.commit()

    out_pick = papertrade.papertrade_pick(papertrade.PickRequest(snapshot_date="2026-02-07", limit=10))
    assert out_pick["picked_rows_inserted"] == 2

    # Mark bets as executed so settlement can proceed
    with sqlite3.connect(db_path) as conn:
        conn.execute("UPDATE paper_bets SET execution_status = 'executed' WHERE execution_status = 'pending_execution'")
        conn.commit()

    out_settle = papertrade.papertrade_settle()
    assert out_settle["settled_count"] == 2

    with sqlite3.connect(db_path) as conn:
        rows = conn.execute(
            """
            SELECT fixture_id, result, roi
            FROM paper_bets
            ORDER BY fixture_id
            """
        ).fetchall()
        by_fixture = {r[0]: r for r in rows}
        assert by_fixture[5101][1] == 1  # Won (3 goals > 2.5)
        assert by_fixture[5101][2] > 0  # Positive ROI on win
        assert by_fixture[5102][1] == 0  # Lost (only home scored)
        assert by_fixture[5102][2] < 0  # Negative ROI on loss


def test_papertrade_summary_returns_expected_aggregates(tmp_path, monkeypatch):
    db_path = tmp_path / "papertrade_summary.db"
    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    monkeypatch.setattr("backend.papertrade_scope.SMALL_BANKROLL_THRESHOLD_EUR", 0.0)
    # M5 is in PICK_EXCLUDED_MARKET_IDS; this test uses M5 as an arbitrary
    # signal for summary aggregates. Restore to (31,) to preserve intent.
    monkeypatch.setattr(
        "scripts.papertrade_value_signals.PICK_EXCLUDED_MARKET_IDS", (31,)
    )

    with sqlite3.connect(db_path) as conn:
        _create_base_schema(conn)
        conn.executemany(
            """
            INSERT INTO fixtures_results (fixture_id, status, goals_home, goals_away, kickoff_utc)
            VALUES (?, ?, ?, ?, ?)
            """,
            [
                (5201, "FT", 3, 1, "2026-02-07T15:30:00+00:00"),
                (5202, "FT", 0, 2, "2026-02-07T17:30:00+00:00"),
            ],
        )
        _insert_signal(conn, "2026-02-07", 5201, 5, "Goals Over/Under", "Over 2.5", 2.20, 0.10, 0.11, 0.48)
        _insert_signal(conn, "2026-02-07", 5202, 8, "Both Teams Score", "Yes", 1.80, 0.04, 0.03, 0.60)
        conn.commit()

    papertrade.papertrade_pick(papertrade.PickRequest(snapshot_date="2026-02-07", limit=10))

    # Mark bets as executed so settlement can proceed
    with sqlite3.connect(db_path) as conn:
        conn.execute("UPDATE paper_bets SET execution_status = 'executed' WHERE execution_status = 'pending_execution'")
        conn.commit()

    papertrade.papertrade_settle()

    data = papertrade.papertrade_summary(snapshot_date="2026-02-07")
    assert data["total_bets"] == 2
    assert data["pending"] == 0
    assert data["wins"] == 1
    assert data["losses"] == 1
    assert data["win_rate"] == 0.5
    assert isinstance(data["breakdown_by_market"], list)
    assert isinstance(data["breakdown_by_book"], list)
    assert len(data["breakdown_by_market"]) == 2
    assert len(data["breakdown_by_book"]) == 1


def test_papertrade_bets_filters_snapshot_and_result(tmp_path, monkeypatch):
    db_path = tmp_path / "papertrade_bets.db"
    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    monkeypatch.setattr("backend.papertrade_scope.SMALL_BANKROLL_THRESHOLD_EUR", 0.0)
    # M5 is in PICK_EXCLUDED_MARKET_IDS; this test uses M5 as an arbitrary
    # signal for bets-filter logic. Restore to (31,) to preserve intent.
    monkeypatch.setattr(
        "scripts.papertrade_value_signals.PICK_EXCLUDED_MARKET_IDS", (31,)
    )

    with sqlite3.connect(db_path) as conn:
        _create_base_schema(conn)
        conn.executemany(
            """
            INSERT INTO fixtures_results (fixture_id, status, goals_home, goals_away, kickoff_utc)
            VALUES (?, ?, ?, ?, ?)
            """,
            [
                (5301, "FT", 2, 1, "2026-02-07T15:30:00+00:00"),
                (5302, "FT", 0, 1, "2026-02-07T17:30:00+00:00"),
                (5303, "NS", None, None, "2026-02-08T19:30:00+00:00"),
            ],
        )
        _insert_signal(conn, "2026-02-07", 5301, 5, "Goals Over/Under", "Over 2.5", 2.00, 0.11, 0.10, 0.50)
        _insert_signal(conn, "2026-02-07", 5302, 8, "Both Teams Score", "Yes", 1.90, 0.05, 0.04, 0.55)
        _insert_signal(conn, "2026-02-08", 5303, 5, "Goals Over/Under", "Under 2.5", 1.85, 0.03, 0.02, 0.52)
        conn.commit()

    papertrade.papertrade_pick(papertrade.PickRequest(snapshot_date="2026-02-07", limit=10))
    papertrade.papertrade_pick(papertrade.PickRequest(snapshot_date="2026-02-08", limit=10))

    # Mark bets as executed so settlement can proceed
    with sqlite3.connect(db_path) as conn:
        conn.execute("UPDATE paper_bets SET execution_status = 'executed' WHERE execution_status = 'pending_execution'")
        conn.commit()

    papertrade.papertrade_settle()

    data_snapshot = papertrade.papertrade_bets(snapshot_date="2026-02-07", market_id=None, result=None, limit=100, offset=0)
    assert data_snapshot["count"] == 2
    assert all(item["snapshot_date"] == "2026-02-07" for item in data_snapshot["items"])

    data_win = papertrade.papertrade_bets(snapshot_date=None, market_id=None, result="win", limit=100, offset=0)
    assert data_win["count"] >= 1
    assert all(item["result"] == 1 for item in data_win["items"])
