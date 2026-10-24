import sqlite3
import tempfile
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.papertrade_value_signals import (  # noqa: E402
    _final_statuses_sql_list,
    _result_for_market,
    ensure_paper_bets_schema,
    pick_paper_bets,
    settle_pending_bets,
)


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
            status TEXT NOT NULL,
            goals_home INTEGER,
            goals_away INTEGER,
            kickoff_utc TEXT
        );
        """
    )
    conn.commit()


def test_pick_inserts_unique_rows_deterministically(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("scripts.papertrade_value_signals.PICK_EXCLUDED_MARKET_IDS", (31,))
    with tempfile.NamedTemporaryFile(suffix=".db") as tf:
        with sqlite3.connect(tf.name) as conn:
            _create_base_schema(conn)
            ensure_paper_bets_schema(conn)

            snapshot = "2026-02-07"
            conn.executemany(
                """
                INSERT INTO fixtures_results (fixture_id, status, goals_home, goals_away, kickoff_utc)
                VALUES (?, ?, ?, ?, ?)
                """,
                [
                    (1001, "NS", None, None, "2026-02-07T15:30:00+00:00"),
                    (1002, "NS", None, None, "2026-02-07T17:30:00+00:00"),
                    (1003, "NS", None, None, "2026-02-07T19:30:00+00:00"),
                ],
            )
            conn.executemany(
                """
                INSERT INTO prematch_value_signals (
                    snapshot_date, fixture_id, market_id, market_name, selection,
                    bookmaker_exec_id, bookmaker_exec_name, odd_exec,
                    fair_odds, edge, ev_market, kickoff_utc, status, p_ref_novig, note
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (snapshot, 1001, 5, "Goals Over/Under", "Over 2.5", 11, "1xBet", 2.00, 1.90, 0.11, 0.20, "2026-02-07T15:30:00+00:00", "NS", 0.50, None),
                    (snapshot, 1002, 5, "Goals Over/Under", "Over 2.5", 11, "1xBet", 2.10, 1.90, 0.15, 0.20, "2026-02-07T17:30:00+00:00", "NS", 0.50, None),
                    (snapshot, 1003, 5, "Goals Over/Under", "Over 2.5", 11, "1xBet", 1.80, 1.70, 0.05, 0.10, "2026-02-07T19:30:00+00:00", "NS", 0.58, None),
                ],
            )
            conn.commit()

            out_1 = pick_paper_bets(
                conn,
                snapshot_date=snapshot,
                market_id=5,
                min_edge=0.0,
                min_ev=0.0,
                only_complete_baseline=True,
                include_incomplete=False,
                limit=2,
            )
            assert out_1["picked_rows_inserted"] == 2
            assert out_1["skipped_existing"] == 0

            rows = conn.execute(
                """
                SELECT fixture_id
                FROM paper_bets
                ORDER BY id ASC
                """
            ).fetchall()
            assert [r[0] for r in rows] == [1002, 1001]

            out_2 = pick_paper_bets(
                conn,
                snapshot_date=snapshot,
                market_id=5,
                min_edge=0.0,
                min_ev=0.0,
                only_complete_baseline=True,
                include_incomplete=False,
                limit=2,
            )
            assert out_2["picked_rows_inserted"] == 0
            assert out_2.get("skipped_active_exposure", 0) + out_2["skipped_existing"] > 0
            count = conn.execute("SELECT COUNT(*) FROM paper_bets").fetchone()[0]
            assert count == 2


def test_pick_prefers_betfair_over_1xbet_when_same_selection(monkeypatch: pytest.MonkeyPatch) -> None:
    """When both Betfair (100) and 1xBet (11) have odds for the same
    (fixture, market, selection), pick from Betfair — reduces dependence
    on 1xBet for execution."""
    monkeypatch.setattr("scripts.papertrade_value_signals.PICK_EXCLUDED_MARKET_IDS", (31,))
    with tempfile.NamedTemporaryFile(suffix=".db") as tf:
        with sqlite3.connect(tf.name) as conn:
            _create_base_schema(conn)
            ensure_paper_bets_schema(conn)

            snapshot = "2026-02-07"
            conn.execute(
                """
                INSERT INTO fixtures_results (fixture_id, status, goals_home, goals_away, kickoff_utc)
                VALUES (?, ?, ?, ?, ?)
                """,
                (3001, "NS", None, None, "2026-02-07T15:30:00+00:00"),
            )
            conn.executemany(
                """
                INSERT INTO prematch_value_signals (
                    snapshot_date, fixture_id, market_id, market_name, selection,
                    bookmaker_exec_id, bookmaker_exec_name, odd_exec,
                    fair_odds, edge, ev_market, kickoff_utc, status, p_ref_novig, note
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (snapshot, 3001, 5, "Goals Over/Under", "Over 2.5", 11, "1xBet", 2.00, 1.90, 0.11, 0.20, "2026-02-07T15:30:00+00:00", "NS", 0.50, None),
                    (snapshot, 3001, 5, "Goals Over/Under", "Over 2.5", 100, "Betfair Exchange", 2.05, 1.90, 0.13, 0.22, "2026-02-07T15:30:00+00:00", "NS", 0.50, None),
                ],
            )
            conn.commit()

            out = pick_paper_bets(
                conn,
                snapshot_date=snapshot,
                market_id=5,
                min_edge=0.0,
                min_ev=0.0,
                only_complete_baseline=True,
                include_incomplete=False,
                limit=5,
            )
            assert out["picked_rows_inserted"] == 1
            row = conn.execute(
                "SELECT bookmaker_exec_id, bookmaker_exec_name FROM paper_bets WHERE fixture_id = 3001"
            ).fetchone()
            assert int(row[0]) == 100
            assert row[1] == "Betfair Exchange"


def test_pick_falls_back_to_1xbet_when_no_betfair_signal(monkeypatch: pytest.MonkeyPatch) -> None:
    """If Betfair has no signal for the selection, use 1xBet."""
    monkeypatch.setattr("scripts.papertrade_value_signals.PICK_EXCLUDED_MARKET_IDS", (31,))
    with tempfile.NamedTemporaryFile(suffix=".db") as tf:
        with sqlite3.connect(tf.name) as conn:
            _create_base_schema(conn)
            ensure_paper_bets_schema(conn)

            snapshot = "2026-02-07"
            conn.execute(
                """
                INSERT INTO fixtures_results (fixture_id, status, goals_home, goals_away, kickoff_utc)
                VALUES (?, ?, ?, ?, ?)
                """,
                (3002, "NS", None, None, "2026-02-07T15:30:00+00:00"),
            )
            conn.execute(
                """
                INSERT INTO prematch_value_signals (
                    snapshot_date, fixture_id, market_id, market_name, selection,
                    bookmaker_exec_id, bookmaker_exec_name, odd_exec,
                    fair_odds, edge, ev_market, kickoff_utc, status, p_ref_novig, note
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (snapshot, 3002, 5, "Goals Over/Under", "Over 2.5", 11, "1xBet", 2.00, 1.90, 0.11, 0.20, "2026-02-07T15:30:00+00:00", "NS", 0.50, None),
            )
            conn.commit()

            out = pick_paper_bets(
                conn,
                snapshot_date=snapshot,
                market_id=5,
                min_edge=0.0,
                min_ev=0.0,
                only_complete_baseline=True,
                include_incomplete=False,
                limit=5,
            )
            assert out["picked_rows_inserted"] == 1
            row = conn.execute(
                "SELECT bookmaker_exec_id FROM paper_bets WHERE fixture_id = 3002"
            ).fetchone()
            assert int(row[0]) == 11


def test_pick_excludes_market_5_even_when_signal_is_eligible() -> None:
    """Tactical exclusion: M5 signals must not enter paper_bets while the
    fair_odds calibration gap is being investigated (+27pp gap on n=39).
    Signals are still generated; only the picker drops them."""
    from scripts.papertrade_value_signals import PICK_EXCLUDED_MARKET_IDS

    assert 5 in PICK_EXCLUDED_MARKET_IDS, "M5 must stay in PICK_EXCLUDED_MARKET_IDS"

    with tempfile.NamedTemporaryFile(suffix=".db") as tf:
        with sqlite3.connect(tf.name) as conn:
            _create_base_schema(conn)
            ensure_paper_bets_schema(conn)

            snapshot = "2026-04-17"
            conn.execute(
                "INSERT INTO fixtures_results (fixture_id, status, goals_home, goals_away, kickoff_utc) "
                "VALUES (?, ?, ?, ?, ?)",
                (4001, "NS", None, None, "2026-04-17T19:30:00+00:00"),
            )
            # Highly eligible M5 signal: strong edge, good odds, Betfair, pinnacle ref.
            conn.execute(
                """
                INSERT INTO prematch_value_signals (
                    snapshot_date, fixture_id, market_id, market_name, selection,
                    bookmaker_exec_id, bookmaker_exec_name, odd_exec,
                    fair_odds, edge, ev_market, kickoff_utc, status, p_ref_novig, note
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (snapshot, 4001, 5, "Goals Over/Under", "Over 2.5",
                 100, "Betfair Exchange", 2.10, 1.80, 0.16, 0.25,
                 "2026-04-17T19:30:00+00:00", "NS", 0.55, None),
            )
            conn.commit()

            # No market_id filter → picker iterates across all markets,
            # and PICK_EXCLUDED_MARKET_IDS must drop M5.
            out = pick_paper_bets(
                conn,
                snapshot_date=snapshot,
                market_id=None,
                min_edge=0.0,
                min_ev=0.0,
                only_complete_baseline=True,
                include_incomplete=False,
                limit=10,
            )
            assert out["picked_rows_inserted"] == 0
            assert out["candidates_seen"] == 0

            count = conn.execute(
                "SELECT COUNT(*) FROM paper_bets WHERE market_id = 5"
            ).fetchone()[0]
            assert count == 0

            # Signal itself must still be present — exclusion is at pick layer.
            sig_count = conn.execute(
                "SELECT COUNT(*) FROM prematch_value_signals WHERE market_id = 5"
            ).fetchone()[0]
            assert sig_count == 1


def test_settle_computes_result_and_roi_for_market_5_and_8() -> None:
    with tempfile.NamedTemporaryFile(suffix=".db") as tf:
        with sqlite3.connect(tf.name) as conn:
            _create_base_schema(conn)
            ensure_paper_bets_schema(conn)

            conn.executemany(
                """
                INSERT INTO fixtures_results (fixture_id, status, goals_home, goals_away, kickoff_utc)
                VALUES (?, ?, ?, ?, ?)
                """,
                [
                    (2001, "FT", 1, 1, "2026-02-07T15:30:00+00:00"),
                    (2002, "FT", 2, 1, "2026-02-07T17:30:00+00:00"),
                ],
            )

            conn.executemany(
                """
                INSERT INTO paper_bets (
                    snapshot_date, fixture_id, market_id, market_name, selection,
                    bookmaker_exec_id, bookmaker_exec_name, odd_exec, fair_odds, edge, ev_market,
                    kickoff_utc, status_at_pick, picked_at_utc, result, roi, note, execution_status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    ("2026-02-07", 2001, 5, "Goals Over/Under", "Over 2.5", 11, "1xBet", 1.80, 1.90, 0.02, 0.01, "2026-02-07T15:30:00+00:00", "NS", "2026-02-07T10:00:00Z", None, None, None, "executed"),
                    ("2026-02-07", 2002, 8, "Both Teams Score", "Yes", 11, "1xBet", 2.10, 2.00, 0.05, 0.06, "2026-02-07T17:30:00+00:00", "NS", "2026-02-07T10:00:00Z", None, None, None, "executed"),
                ],
            )
            conn.commit()

            settled = settle_pending_bets(conn)
            assert settled == 2

            rows = conn.execute(
                """
                SELECT fixture_id, result, roi, settled_at_utc
                FROM paper_bets
                ORDER BY fixture_id
                """
            ).fetchall()
            by_fixture = {r[0]: r for r in rows}

            assert by_fixture[2001][1] == 0
            assert by_fixture[2001][2] == -1.0
            assert by_fixture[2001][3] is not None

            assert by_fixture[2002][1] == 1
            assert by_fixture[2002][2] == 1.1
            assert by_fixture[2002][3] is not None


@pytest.mark.parametrize(
    ("market_id", "selection", "goals_home", "goals_away", "expected"),
    [
        (1, "Home", 2, 1, 1),
        (1, " home ", 0, 1, 0),
        (1, "Draw", 1, 1, 1),
        (1, "dRaW", 3, 2, 0),
        (1, "Away", 0, 2, 1),
        (1, " AWAY ", 2, 0, 0),
    ],
)
def test_result_for_market_1_match_winner_table(
    market_id: int,
    selection: str,
    goals_home: int,
    goals_away: int,
    expected: int,
) -> None:
    assert _result_for_market(market_id, selection, goals_home, goals_away) == expected


def test_settle_market_1_bet_is_not_skipped() -> None:
    with tempfile.NamedTemporaryFile(suffix=".db") as tf:
        with sqlite3.connect(tf.name) as conn:
            _create_base_schema(conn)
            ensure_paper_bets_schema(conn)

            conn.execute(
                """
                INSERT INTO fixtures_results (fixture_id, status, goals_home, goals_away, kickoff_utc)
                VALUES (?, ?, ?, ?, ?)
                """,
                (2101, "FT", 2, 0, "2026-02-07T15:30:00+00:00"),
            )
            conn.execute(
                """
                INSERT INTO paper_bets (
                    snapshot_date, fixture_id, market_id, market_name, selection,
                    bookmaker_exec_id, bookmaker_exec_name, odd_exec, fair_odds, edge, ev_market,
                    kickoff_utc, status_at_pick, picked_at_utc, result, roi, note, execution_status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                ("2026-02-07", 2101, 1, "Match Winner", "Home", 11, "1xBet", 2.20, 2.00, 0.10, 0.11, "2026-02-07T15:30:00+00:00", "NS", "2026-02-07T10:00:00Z", None, None, None, "executed"),
            )
            conn.commit()

            settled = settle_pending_bets(conn)
            assert settled == 1

            row = conn.execute(
                "SELECT result, roi, settled_at_utc FROM paper_bets WHERE fixture_id = ?",
                (2101,),
            ).fetchone()
            assert row[0] == 1
            assert row[1] == pytest.approx(1.2)
            assert row[2] is not None


def test_pending_stays_pending_when_fixture_not_ft() -> None:
    with tempfile.NamedTemporaryFile(suffix=".db") as tf:
        with sqlite3.connect(tf.name) as conn:
            _create_base_schema(conn)
            ensure_paper_bets_schema(conn)

            conn.execute(
                """
                INSERT INTO fixtures_results (fixture_id, status, goals_home, goals_away, kickoff_utc)
                VALUES (?, ?, ?, ?, ?)
                """,
                (3001, "NS", None, None, "2026-02-07T15:30:00+00:00"),
            )
            conn.execute(
                """
                INSERT INTO paper_bets (
                    snapshot_date, fixture_id, market_id, market_name, selection,
                    bookmaker_exec_id, bookmaker_exec_name, odd_exec, fair_odds, edge, ev_market,
                    kickoff_utc, status_at_pick, picked_at_utc, result, roi, note
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                ("2026-02-07", 3001, 8, "Both Teams Score", "Yes", 11, "1xBet", 1.95, 1.90, 0.02, 0.03, "2026-02-07T15:30:00+00:00", "NS", "2026-02-07T10:00:00Z", None, None, None),
            )
            conn.commit()

            settled = settle_pending_bets(conn)
            assert settled == 0

            row = conn.execute(
                "SELECT result, roi, settled_at_utc FROM paper_bets WHERE fixture_id = ?",
                (3001,),
            ).fetchone()
            assert row[0] is None
            assert row[1] is None
            assert row[2] is None


def test_final_statuses_sql_list_includes_aet_and_pen() -> None:
    sql_list = _final_statuses_sql_list()
    for status in ("AET", "FT", "PEN"):
        assert f"'{status}'" in sql_list, f"Missing {status} in _final_statuses_sql_list()"


@pytest.mark.parametrize("final_status", ["AET", "PEN"])
def test_settle_works_for_aet_and_pen(final_status: str) -> None:
    """AET/PEN fixtures must settle the same way as FT."""
    with tempfile.NamedTemporaryFile(suffix=".db") as tf:
        with sqlite3.connect(tf.name) as conn:
            _create_base_schema(conn)
            ensure_paper_bets_schema(conn)

            conn.execute(
                """
                INSERT INTO fixtures_results (fixture_id, status, goals_home, goals_away, kickoff_utc)
                VALUES (?, ?, ?, ?, ?)
                """,
                (4001, final_status, 3, 1, "2026-02-07T15:30:00+00:00"),
            )
            conn.execute(
                """
                INSERT INTO paper_bets (
                    snapshot_date, fixture_id, market_id, market_name, selection,
                    bookmaker_exec_id, bookmaker_exec_name, odd_exec, fair_odds, edge, ev_market,
                    kickoff_utc, status_at_pick, picked_at_utc, result, roi, note, execution_status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                ("2026-02-07", 4001, 1, "Match Winner", "Home", 11, "1xBet", 2.00, 1.90, 0.05, 0.06, "2026-02-07T15:30:00+00:00", "NS", "2026-02-07T10:00:00Z", None, None, None, "executed"),
            )
            conn.commit()

            settled = settle_pending_bets(conn)
            assert settled == 1

            row = conn.execute(
                "SELECT result, roi, settled_at_utc FROM paper_bets WHERE fixture_id = ?",
                (4001,),
            ).fetchone()
            assert row[0] == 1  # Home won (3-1)
            assert row[1] == pytest.approx(1.0)  # stake=1 * (2.0-1) = 1.0
            assert row[2] is not None
