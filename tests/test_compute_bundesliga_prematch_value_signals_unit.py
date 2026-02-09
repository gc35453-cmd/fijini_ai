import sqlite3
import tempfile
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from scripts.compute_bundesliga_prematch_value_signals import compute_and_upsert


def _create_base_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE odds_prematch (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            snapshot_date TEXT NOT NULL,
            fixture_id INTEGER NOT NULL,
            league_id INTEGER NOT NULL,
            season INTEGER NOT NULL,
            bookmaker_id INTEGER NOT NULL,
            bookmaker_name TEXT NOT NULL,
            bet_id INTEGER NOT NULL,
            bet_name TEXT NOT NULL,
            value TEXT NOT NULL,
            odd REAL NOT NULL,
            fetched_at_utc TEXT NOT NULL,
            UNIQUE(snapshot_date, fixture_id, bookmaker_id, bet_id, value)
        );
        """
    )
    conn.execute(
        """
        CREATE TABLE fixtures_results (
            fixture_id INTEGER PRIMARY KEY,
            league_id INTEGER NOT NULL,
            season INTEGER NOT NULL,
            kickoff_utc TEXT NOT NULL,
            home_team TEXT NOT NULL,
            away_team TEXT NOT NULL,
            status TEXT NOT NULL,
            goals_home INTEGER,
            goals_away INTEGER,
            updated_at_utc TEXT NOT NULL
        );
        """
    )
    conn.commit()


def test_compute_ou25_no_vig_and_edge() -> None:
    with tempfile.NamedTemporaryFile(suffix=".db") as tf:
        with sqlite3.connect(tf.name) as conn:
            _create_base_schema(conn)

            snapshot = "2026-02-07"
            fid = 1388504

            conn.execute(
                """
                INSERT INTO fixtures_results
                (fixture_id, league_id, season, kickoff_utc, home_team, away_team, status, goals_home, goals_away, updated_at_utc)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (fid, 78, 2025, "2026-02-07T20:30:00+00:00", "A", "B", "FT", 3, 2, "2026-02-08T00:00:00Z"),
            )

            conn.executemany(
                """
                INSERT INTO odds_prematch
                (snapshot_date, fixture_id, league_id, season, bookmaker_id, bookmaker_name, bet_id, bet_name, value, odd, fetched_at_utc)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (snapshot, fid, 78, 2025, 4, "Pinnacle", 5, "Goals Over/Under", "Over 2.5", 1.48, "2026-02-07T21:46:59Z"),
                    (snapshot, fid, 78, 2025, 4, "Pinnacle", 5, "Goals Over/Under", "Under 2.5", 2.57, "2026-02-07T21:46:59Z"),
                    (snapshot, fid, 78, 2025, 11, "1xBet", 5, "Goals Over/Under", "Over 2.5", 1.46, "2026-02-07T21:46:59Z"),
                    (snapshot, fid, 78, 2025, 11, "1xBet", 5, "Goals Over/Under", "Under 2.5", 2.49, "2026-02-07T21:46:59Z"),
                ],
            )
            conn.commit()

            summary = compute_and_upsert(conn, snapshot_date=snapshot)
            assert summary["rows_upserted"] > 0

            rows = conn.execute(
                """
                SELECT selection, p_ref_novig, fair_odds, odd_exec, edge, ev_market, outcome, bookmaker_exec_id, bookmaker_exec_name
                FROM prematch_value_signals
                WHERE snapshot_date = ?
                  AND fixture_id = ?
                  AND market_id = 5
                ORDER BY selection
                """,
                (snapshot, fid),
            ).fetchall()

            assert len(rows) == 2
            by_sel = {r[0]: r for r in rows}
            assert by_sel["Over 2.5"][6] == 1
            assert by_sel["Under 2.5"][6] == 0
            assert by_sel["Over 2.5"][1] is not None
            assert by_sel["Under 2.5"][1] is not None
            assert by_sel["Over 2.5"][7] == 11
            assert by_sel["Over 2.5"][8] == "1xBet"
            assert by_sel["Under 2.5"][7] == 11
            assert by_sel["Under 2.5"][8] == "1xBet"


def test_btts_missing_baseline_keeps_note_and_null_probs() -> None:
    with tempfile.NamedTemporaryFile(suffix=".db") as tf:
        with sqlite3.connect(tf.name) as conn:
            _create_base_schema(conn)
            snapshot = "2026-02-07"
            fid = 1388504

            conn.execute(
                """
                INSERT INTO fixtures_results
                (fixture_id, league_id, season, kickoff_utc, home_team, away_team, status, goals_home, goals_away, updated_at_utc)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (fid, 78, 2025, "2026-02-07T20:30:00+00:00", "A", "B", "NS", None, None, "2026-02-07T00:00:00Z"),
            )

            conn.executemany(
                """
                INSERT INTO odds_prematch
                (snapshot_date, fixture_id, league_id, season, bookmaker_id, bookmaker_name, bet_id, bet_name, value, odd, fetched_at_utc)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (snapshot, fid, 78, 2025, 11, "1xBet", 8, "Both Teams Score", "Yes", 1.58, "2026-02-07T21:46:59Z"),
                    (snapshot, fid, 78, 2025, 11, "1xBet", 8, "Both Teams Score", "No", 2.26, "2026-02-07T21:46:59Z"),
                ],
            )
            conn.commit()

            compute_and_upsert(conn, snapshot_date=snapshot)
            rows = conn.execute(
                """
                SELECT selection, p_ref_novig, note
                FROM prematch_value_signals
                WHERE snapshot_date = ?
                  AND fixture_id = ?
                  AND market_id = 8
                ORDER BY selection
                """,
                (snapshot, fid),
            ).fetchall()
            assert len(rows) == 2
            for sel, pnv, note in rows:
                assert pnv is None
                assert note is not None
                assert "missing baseline odds for no-vig (bookmaker_id=4)" in note


def test_compute_picks_best_exec_bookmaker_per_selection() -> None:
    with tempfile.NamedTemporaryFile(suffix=".db") as tf:
        with sqlite3.connect(tf.name) as conn:
            _create_base_schema(conn)
            snapshot = "2026-02-07"
            fid = 1388505

            conn.execute(
                """
                INSERT INTO fixtures_results
                (fixture_id, league_id, season, kickoff_utc, home_team, away_team, status, goals_home, goals_away, updated_at_utc)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (fid, 78, 2025, "2026-02-07T19:30:00+00:00", "C", "D", "NS", None, None, "2026-02-07T00:00:00Z"),
            )

            conn.executemany(
                """
                INSERT INTO odds_prematch
                (snapshot_date, fixture_id, league_id, season, bookmaker_id, bookmaker_name, bet_id, bet_name, value, odd, fetched_at_utc)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (snapshot, fid, 78, 2025, 4, "Pinnacle", 5, "Goals Over/Under", "Over 2.5", 1.50, "2026-02-07T21:46:59Z"),
                    (snapshot, fid, 78, 2025, 4, "Pinnacle", 5, "Goals Over/Under", "Under 2.5", 2.60, "2026-02-07T21:46:59Z"),
                    (snapshot, fid, 78, 2025, 11, "1xBet", 5, "Goals Over/Under", "Over 2.5", 1.92, "2026-02-07T21:46:59Z"),
                    (snapshot, fid, 78, 2025, 11, "1xBet", 5, "Goals Over/Under", "Under 2.5", 2.40, "2026-02-07T21:46:59Z"),
                    (snapshot, fid, 78, 2025, 8, "Bet365", 5, "Goals Over/Under", "Over 2.5", 1.95, "2026-02-07T21:46:59Z"),
                    (snapshot, fid, 78, 2025, 8, "Bet365", 5, "Goals Over/Under", "Under 2.5", 2.38, "2026-02-07T21:46:59Z"),
                ],
            )
            conn.commit()

            summary = compute_and_upsert(conn, snapshot_date=snapshot, exec_book_ids=(11, 8))
            assert summary["rows_upserted"] == 2

            rows = conn.execute(
                """
                SELECT selection, odd_exec, bookmaker_exec_id, bookmaker_exec_name
                FROM prematch_value_signals
                WHERE snapshot_date = ?
                  AND fixture_id = ?
                  AND market_id = 5
                ORDER BY selection
                """,
                (snapshot, fid),
            ).fetchall()
            assert len(rows) == 2
            by_sel = {r[0]: r for r in rows}

            assert by_sel["Over 2.5"][1] == 1.95
            assert by_sel["Over 2.5"][2] == 8
            assert by_sel["Over 2.5"][3] == "Bet365"

            assert by_sel["Under 2.5"][1] == 2.40
            assert by_sel["Under 2.5"][2] == 11
            assert by_sel["Under 2.5"][3] == "1xBet"


def test_compute_exec_odd_tie_breaks_by_smaller_bookmaker_id() -> None:
    with tempfile.NamedTemporaryFile(suffix=".db") as tf:
        with sqlite3.connect(tf.name) as conn:
            _create_base_schema(conn)
            snapshot = "2026-02-07"
            fid = 1388506

            conn.execute(
                """
                INSERT INTO fixtures_results
                (fixture_id, league_id, season, kickoff_utc, home_team, away_team, status, goals_home, goals_away, updated_at_utc)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (fid, 78, 2025, "2026-02-07T18:00:00+00:00", "E", "F", "NS", None, None, "2026-02-07T00:00:00Z"),
            )

            conn.executemany(
                """
                INSERT INTO odds_prematch
                (snapshot_date, fixture_id, league_id, season, bookmaker_id, bookmaker_name, bet_id, bet_name, value, odd, fetched_at_utc)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (snapshot, fid, 78, 2025, 4, "Pinnacle", 8, "Both Teams Score", "Yes", 1.80, "2026-02-07T21:46:59Z"),
                    (snapshot, fid, 78, 2025, 4, "Pinnacle", 8, "Both Teams Score", "No", 2.10, "2026-02-07T21:46:59Z"),
                    (snapshot, fid, 78, 2025, 11, "1xBet", 8, "Both Teams Score", "Yes", 1.95, "2026-02-07T21:46:59Z"),
                    (snapshot, fid, 78, 2025, 11, "1xBet", 8, "Both Teams Score", "No", 1.95, "2026-02-07T21:46:59Z"),
                    (snapshot, fid, 78, 2025, 8, "Bet365", 8, "Both Teams Score", "Yes", 1.95, "2026-02-07T21:46:59Z"),
                    (snapshot, fid, 78, 2025, 8, "Bet365", 8, "Both Teams Score", "No", 1.95, "2026-02-07T21:46:59Z"),
                ],
            )
            conn.commit()

            summary = compute_and_upsert(conn, snapshot_date=snapshot, exec_book_ids=(11, 8))
            assert summary["rows_upserted"] == 2

            rows = conn.execute(
                """
                SELECT selection, odd_exec, bookmaker_exec_id, bookmaker_exec_name
                FROM prematch_value_signals
                WHERE snapshot_date = ?
                  AND fixture_id = ?
                  AND market_id = 8
                ORDER BY selection
                """,
                (snapshot, fid),
            ).fetchall()
            assert len(rows) == 2
            for selection, odd_exec, exec_id, exec_name in rows:
                assert selection in {"Yes", "No"}
                assert odd_exec == 1.95
                assert exec_id == 8
                assert exec_name == "Bet365"
