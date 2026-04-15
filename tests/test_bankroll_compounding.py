"""Tests for EUR bankroll compounding, adaptive Kelly, drawdown, and execution flow."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest

from scripts.papertrade_value_signals import (
    adaptive_kelly_params,
    ensure_bankroll_schema,
    ensure_paper_bets_schema,
    get_current_bankroll_eur,
    is_bankroll_ruined,
    is_drawdown_paused,
    pick_paper_bets,
    record_bankroll_event,
    settle_pending_bets,
)


def _create_base_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS fixtures_results (
            fixture_id INTEGER PRIMARY KEY,
            status TEXT,
            goals_home INTEGER,
            goals_away INTEGER,
            kickoff_utc TEXT,
            home_team TEXT,
            away_team TEXT,
            league_id INTEGER,
            season INTEGER
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS prematch_value_signals (
            id INTEGER PRIMARY KEY,
            snapshot_date TEXT, fixture_id INTEGER, market_id INTEGER,
            market_name TEXT, selection TEXT,
            bookmaker_exec_id INTEGER, bookmaker_exec_name TEXT,
            odd_exec REAL, fair_odds REAL, edge REAL, ev_market REAL,
            kickoff_utc TEXT, status TEXT, p_ref_novig REAL, note TEXT,
            outcome INTEGER, p_ref_raw REAL,
            bookmaker_ref_id INTEGER DEFAULT 4,
            model_source TEXT DEFAULT 'calibrated_b3',
            model_prob REAL, line REAL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS fixture_statistics (
            id INTEGER PRIMARY KEY,
            fixture_id INTEGER, team_id INTEGER,
            shots_on_goal INTEGER, shots_off_goal INTEGER,
            total_shots INTEGER, blocked_shots INTEGER,
            shots_inside_box INTEGER, shots_outside_box INTEGER,
            fouls INTEGER, corner_kicks INTEGER,
            offsides INTEGER, ball_possession TEXT,
            yellow_cards INTEGER, red_cards INTEGER,
            goalkeeper_saves INTEGER, total_passes INTEGER,
            passes_accurate INTEGER, passes_pct TEXT,
            expected_goals REAL
        )
        """
    )
    conn.commit()


def _insert_signal(conn, snapshot_date, fixture_id, market_id, market_name, selection, odd_exec, edge, ev_market, p_ref, note=None):
    conn.execute(
        """
        INSERT INTO prematch_value_signals
        (snapshot_date, fixture_id, market_id, market_name, selection,
         bookmaker_exec_id, bookmaker_exec_name, odd_exec, fair_odds, edge, ev_market,
         kickoff_utc, status, p_ref_novig, note, bookmaker_ref_id, model_source, model_prob)
        VALUES (?, ?, ?, ?, ?, 11, '1xBet', ?, 2.0, ?, ?, '2026-04-05T15:30:00+00:00', 'NS', ?, ?, 4, 'calibrated_b3', ?)
        """,
        (snapshot_date, fixture_id, market_id, market_name, selection, odd_exec, edge, ev_market, p_ref, note, p_ref),
    )


# ---------------------------------------------------------------------------
# Schema / init
# ---------------------------------------------------------------------------


def test_ensure_bankroll_schema_idempotent(tmp_path):
    db_path = tmp_path / "test.db"
    with sqlite3.connect(str(db_path)) as conn:
        ensure_bankroll_schema(conn)
        ensure_bankroll_schema(conn)  # second call
        count = conn.execute("SELECT COUNT(*) FROM bankroll_ledger WHERE event_type = 'init'").fetchone()[0]
        assert count == 1
        balance = get_current_bankroll_eur(conn)
        assert balance == 18.0


def test_get_current_bankroll_after_init(tmp_path):
    db_path = tmp_path / "test.db"
    with sqlite3.connect(str(db_path)) as conn:
        ensure_bankroll_schema(conn)
        assert get_current_bankroll_eur(conn) == 18.0


# ---------------------------------------------------------------------------
# Record events / compounding
# ---------------------------------------------------------------------------


def test_record_win_compounds(tmp_path):
    db_path = tmp_path / "test.db"
    with sqlite3.connect(str(db_path)) as conn:
        ensure_bankroll_schema(conn)
        new_bal = record_bankroll_event(conn, "settle_win", 1, 0.594)
        assert abs(new_bal - 18.594) < 1e-9


def test_record_loss_compounds(tmp_path):
    db_path = tmp_path / "test.db"
    with sqlite3.connect(str(db_path)) as conn:
        ensure_bankroll_schema(conn)
        new_bal = record_bankroll_event(conn, "settle_loss", 1, -0.54)
        assert abs(new_bal - 17.46) < 1e-9


def test_settlement_idempotent(tmp_path):
    db_path = tmp_path / "test.db"
    with sqlite3.connect(str(db_path)) as conn:
        ensure_bankroll_schema(conn)
        record_bankroll_event(conn, "settle_win", 1, 0.50)
        bal1 = get_current_bankroll_eur(conn)
        record_bankroll_event(conn, "settle_win", 1, 0.50)  # duplicate
        bal2 = get_current_bankroll_eur(conn)
        assert abs(bal1 - bal2) < 1e-9
        count = conn.execute(
            "SELECT COUNT(*) FROM bankroll_ledger WHERE event_type = 'settle_win' AND paper_bet_id = 1"
        ).fetchone()[0]
        assert count == 1


def test_balance_floor_at_zero(tmp_path):
    db_path = tmp_path / "test.db"
    with sqlite3.connect(str(db_path)) as conn:
        ensure_bankroll_schema(conn)
        new_bal = record_bankroll_event(conn, "settle_loss", 1, -100.0)
        assert new_bal == 0.0


def test_deposit_increases_bankroll(tmp_path):
    db_path = tmp_path / "test.db"
    with sqlite3.connect(str(db_path)) as conn:
        ensure_bankroll_schema(conn)
        new_bal = record_bankroll_event(conn, "deposit", None, 10.0, note="test deposit")
        assert abs(new_bal - 28.0) < 1e-9


def test_growth_curve_order(tmp_path):
    db_path = tmp_path / "test.db"
    with sqlite3.connect(str(db_path)) as conn:
        ensure_bankroll_schema(conn)
        record_bankroll_event(conn, "settle_win", 1, 1.0)
        record_bankroll_event(conn, "settle_loss", 2, -0.5)
        rows = conn.execute("SELECT id, balance_after_eur FROM bankroll_ledger ORDER BY id ASC").fetchall()
        ids = [r[0] for r in rows]
        assert ids == sorted(ids)
        assert len(rows) == 3  # init + win + loss


# ---------------------------------------------------------------------------
# Adaptive Kelly
# ---------------------------------------------------------------------------


def test_adaptive_kelly_small_bankroll():
    frac, max_stake = adaptive_kelly_params(18.0)
    assert frac == 0.25
    assert max_stake == 0.06


def test_adaptive_kelly_medium_bankroll():
    frac, max_stake = adaptive_kelly_params(100.0)
    assert frac == 0.167
    assert max_stake == 0.04


def test_adaptive_kelly_large_bankroll():
    frac, max_stake = adaptive_kelly_params(300.0)
    assert frac == 0.125
    assert max_stake == 0.03


# ---------------------------------------------------------------------------
# Ruin / drawdown
# ---------------------------------------------------------------------------


def test_ruin_stops_picks(tmp_path, monkeypatch):
    db_path = tmp_path / "test.db"
    monkeypatch.setattr("backend.papertrade_scope.SMALL_BANKROLL_THRESHOLD_EUR", 0.0)
    with sqlite3.connect(str(db_path)) as conn:
        _create_base_schema(conn)
        ensure_bankroll_schema(conn)
        # Drain bankroll below ruin threshold
        record_bankroll_event(conn, "settle_loss", 1, -17.60)
        conn.commit()
        assert abs(get_current_bankroll_eur(conn) - 0.40) < 1e-9
        assert is_bankroll_ruined(conn)
        result = pick_paper_bets(conn, "2026-04-05")
        assert result["ruin_triggered"] is True


def test_drawdown_pauses_picks(tmp_path, monkeypatch):
    db_path = tmp_path / "test.db"
    monkeypatch.setattr("backend.papertrade_scope.SMALL_BANKROLL_THRESHOLD_EUR", 0.0)
    with sqlite3.connect(str(db_path)) as conn:
        _create_base_schema(conn)
        ensure_bankroll_schema(conn)
        # Grow to peak of 25
        record_bankroll_event(conn, "settle_win", 1, 7.0)
        # Drop by 32% (25 -> 17)
        record_bankroll_event(conn, "settle_loss", 2, -8.0)
        conn.commit()
        assert is_drawdown_paused(conn)
        result = pick_paper_bets(conn, "2026-04-05")
        assert result["drawdown_paused"] is True


def test_drawdown_resumes_after_24h(tmp_path):
    db_path = tmp_path / "test.db"
    with sqlite3.connect(str(db_path)) as conn:
        ensure_bankroll_schema(conn)
        record_bankroll_event(conn, "settle_win", 1, 7.0)
        record_bankroll_event(conn, "settle_loss", 2, -8.0)
        conn.commit()
        # Pretend the breach happened 25h ago
        old_ts = (datetime.now(timezone.utc) - timedelta(hours=25)).isoformat().replace("+00:00", "Z")
        conn.execute(
            "UPDATE bankroll_ledger SET created_at_utc = ? WHERE balance_after_eur <= ?",
            (old_ts, 25.0 * 0.70),
        )
        conn.commit()
        assert not is_drawdown_paused(conn)


def test_no_drawdown_within_threshold(tmp_path):
    db_path = tmp_path / "test.db"
    with sqlite3.connect(str(db_path)) as conn:
        ensure_bankroll_schema(conn)
        record_bankroll_event(conn, "settle_win", 1, 7.0)  # peak=25
        record_bankroll_event(conn, "settle_loss", 2, -5.0)  # 20 = 20% drop
        conn.commit()
        assert not is_drawdown_paused(conn)


# ---------------------------------------------------------------------------
# Min bet enforcement
# ---------------------------------------------------------------------------


def test_min_bet_enforcement(tmp_path, monkeypatch):
    db_path = tmp_path / "test.db"
    monkeypatch.setattr("backend.papertrade_scope.SMALL_BANKROLL_THRESHOLD_EUR", 0.0)
    with sqlite3.connect(str(db_path)) as conn:
        _create_base_schema(conn)
        ensure_bankroll_schema(conn)
        # Set bankroll to 1.0 EUR — any kelly fraction < 10% yields stake < 0.10
        record_bankroll_event(conn, "settle_loss", 1, -17.0)
        conn.commit()
        _insert_signal(conn, "2026-04-05", 9001, 1, "Match Winner", "Home", 2.0, 0.05, 0.05, 0.52)
        conn.execute(
            "INSERT INTO fixtures_results (fixture_id, status, kickoff_utc) VALUES (9001, 'NS', '2026-04-05T15:30:00+00:00')"
        )
        conn.commit()
        result = pick_paper_bets(conn, "2026-04-05", min_edge=0, min_ev=0)
        assert result["skipped_min_bet"] >= 1 or result["picked_rows_inserted"] == 0


# ---------------------------------------------------------------------------
# Pick stores EUR columns
# ---------------------------------------------------------------------------


def test_pick_stores_eur_columns(tmp_path, monkeypatch):
    db_path = tmp_path / "test.db"
    monkeypatch.setattr("backend.papertrade_scope.SMALL_BANKROLL_THRESHOLD_EUR", 0.0)
    with sqlite3.connect(str(db_path)) as conn:
        _create_base_schema(conn)
        ensure_bankroll_schema(conn)
        _insert_signal(conn, "2026-04-05", 9001, 1, "Match Winner", "Home", 2.0, 0.10, 0.12, 0.52)
        conn.execute(
            "INSERT INTO fixtures_results (fixture_id, status, kickoff_utc) VALUES (9001, 'NS', '2026-04-05T15:30:00+00:00')"
        )
        conn.commit()
        result = pick_paper_bets(conn, "2026-04-05", min_edge=0, min_ev=0)
        assert result["picked_rows_inserted"] == 1
        row = conn.execute("SELECT stake_eur, bankroll_at_pick_eur FROM paper_bets WHERE fixture_id = 9001").fetchone()
        assert row[0] is not None and row[0] > 0
        assert row[1] == 18.0


# ---------------------------------------------------------------------------
# Settlement with EUR compounding
# ---------------------------------------------------------------------------


def test_legacy_bets_no_ledger(tmp_path, monkeypatch):
    """Settle bet with stake_eur=NULL (legacy) — no ledger entry, bankroll unchanged."""
    db_path = tmp_path / "test.db"
    monkeypatch.setattr("backend.papertrade_scope.SMALL_BANKROLL_THRESHOLD_EUR", 0.0)
    with sqlite3.connect(str(db_path)) as conn:
        _create_base_schema(conn)
        ensure_paper_bets_schema(conn)
        ensure_bankroll_schema(conn)
        # Insert a legacy bet with no stake_eur
        conn.execute(
            """
            INSERT INTO paper_bets (snapshot_date, fixture_id, market_id, market_name, selection,
                bookmaker_exec_id, bookmaker_exec_name, odd_exec, fair_odds, edge, ev_market,
                kickoff_utc, status_at_pick, picked_at_utc, stake)
            VALUES ('2026-04-05', 9001, 1, 'Match Winner', 'Home', 11, '1xBet', 2.0, 2.0, 0.1, 0.1,
                '2026-04-05T15:30:00+00:00', 'NS', '2026-04-05T10:00:00Z', 0.02)
            """
        )
        conn.execute(
            "INSERT INTO fixtures_results (fixture_id, status, goals_home, goals_away, kickoff_utc) VALUES (9001, 'FT', 2, 1, '2026-04-05T15:30:00+00:00')"
        )
        conn.commit()
        bal_before = get_current_bankroll_eur(conn)
        settle_pending_bets(conn)
        bal_after = get_current_bankroll_eur(conn)
        assert abs(bal_after - bal_before) < 1e-9


def test_settle_win_updates_bankroll(tmp_path, monkeypatch):
    """Settle a winning bet with stake_eur — bankroll increases."""
    db_path = tmp_path / "test.db"
    monkeypatch.setattr("backend.papertrade_scope.SMALL_BANKROLL_THRESHOLD_EUR", 0.0)
    with sqlite3.connect(str(db_path)) as conn:
        _create_base_schema(conn)
        ensure_paper_bets_schema(conn)
        ensure_bankroll_schema(conn)
        conn.execute(
            """
            INSERT INTO paper_bets (snapshot_date, fixture_id, market_id, market_name, selection,
                bookmaker_exec_id, bookmaker_exec_name, odd_exec, fair_odds, edge, ev_market,
                kickoff_utc, status_at_pick, picked_at_utc, stake, stake_eur, bankroll_at_pick_eur,
                execution_status)
            VALUES ('2026-04-05', 9001, 1, 'Match Winner', 'Home', 11, '1xBet', 2.10, 2.0, 0.1, 0.1,
                '2026-04-05T15:30:00+00:00', 'NS', '2026-04-05T10:00:00Z', 0.03, 0.54, 18.0,
                'executed')
            """
        )
        conn.execute(
            "INSERT INTO fixtures_results (fixture_id, status, goals_home, goals_away, kickoff_utc) VALUES (9001, 'FT', 2, 1, '2026-04-05T15:30:00+00:00')"
        )
        conn.commit()
        settle_pending_bets(conn)
        bal = get_current_bankroll_eur(conn)
        # Win: 0.54 * (2.10 - 1) = 0.594
        assert abs(bal - 18.594) < 1e-3
        roi_eur = conn.execute("SELECT roi_eur FROM paper_bets WHERE fixture_id = 9001").fetchone()[0]
        assert abs(roi_eur - 0.594) < 1e-3


# ---------------------------------------------------------------------------
# Execution confirmation flow
# ---------------------------------------------------------------------------


def test_skipped_bet_no_bankroll_impact(tmp_path, monkeypatch):
    """Bet with execution_status='skipped' settles with roi=0, no ledger entry."""
    db_path = tmp_path / "test.db"
    monkeypatch.setattr("backend.papertrade_scope.SMALL_BANKROLL_THRESHOLD_EUR", 0.0)
    with sqlite3.connect(str(db_path)) as conn:
        _create_base_schema(conn)
        ensure_paper_bets_schema(conn)
        ensure_bankroll_schema(conn)
        conn.execute(
            """
            INSERT INTO paper_bets (snapshot_date, fixture_id, market_id, market_name, selection,
                bookmaker_exec_id, bookmaker_exec_name, odd_exec, fair_odds, edge, ev_market,
                kickoff_utc, status_at_pick, picked_at_utc, stake, stake_eur, bankroll_at_pick_eur,
                execution_status)
            VALUES ('2026-04-05', 9001, 1, 'Match Winner', 'Home', 11, '1xBet', 2.10, 2.0, 0.1, 0.1,
                '2026-04-05T15:30:00+00:00', 'NS', '2026-04-05T10:00:00Z', 0.03, 0.54, 18.0,
                'skipped')
            """
        )
        conn.execute(
            "INSERT INTO fixtures_results (fixture_id, status, goals_home, goals_away, kickoff_utc) VALUES (9001, 'FT', 2, 1, '2026-04-05T15:30:00+00:00')"
        )
        conn.commit()
        bal_before = get_current_bankroll_eur(conn)
        settled = settle_pending_bets(conn)
        assert settled == 1
        bal_after = get_current_bankroll_eur(conn)
        assert abs(bal_after - bal_before) < 1e-9
        row = conn.execute("SELECT result, roi, roi_eur FROM paper_bets WHERE fixture_id = 9001").fetchone()
        assert row[0] == 0
        assert row[1] == 0.0
        assert row[2] == 0.0


def test_pending_execution_bet_not_settled_until_confirmed(tmp_path, monkeypatch):
    """Pending picks stay theoretical until explicitly confirmed or skipped."""
    db_path = tmp_path / "test.db"
    monkeypatch.setattr("backend.papertrade_scope.SMALL_BANKROLL_THRESHOLD_EUR", 0.0)
    with sqlite3.connect(str(db_path)) as conn:
        _create_base_schema(conn)
        ensure_paper_bets_schema(conn)
        ensure_bankroll_schema(conn)
        conn.execute(
            """
            INSERT INTO paper_bets (snapshot_date, fixture_id, market_id, market_name, selection,
                bookmaker_exec_id, bookmaker_exec_name, odd_exec, fair_odds, edge, ev_market,
                kickoff_utc, status_at_pick, picked_at_utc, stake, stake_eur, bankroll_at_pick_eur,
                execution_status)
            VALUES ('2026-04-05', 9001, 1, 'Match Winner', 'Home', 11, '1xBet', 2.10, 2.0, 0.1, 0.1,
                '2026-04-05T15:30:00+00:00', 'NS', '2026-04-05T10:00:00Z', 0.03, 0.54, 18.0,
                'pending_execution')
            """
        )
        conn.execute(
            "INSERT INTO fixtures_results (fixture_id, status, goals_home, goals_away, kickoff_utc) VALUES (9001, 'FT', 2, 1, '2026-04-05T15:30:00+00:00')"
        )
        conn.commit()
        bal_before = get_current_bankroll_eur(conn)
        settled = settle_pending_bets(conn)
        assert settled == 0
        bal_after = get_current_bankroll_eur(conn)
        assert abs(bal_after - bal_before) < 1e-9
        row = conn.execute(
            "SELECT result, roi, roi_eur, settled_at_utc FROM paper_bets WHERE fixture_id = 9001"
        ).fetchone()
        assert row[0] is None
        assert row[1] is None
        assert row[2] is None
        assert row[3] is None


def test_executed_odds_used_in_settlement(tmp_path, monkeypatch):
    """Bet confirmed at odds 2.20 (original 2.10) — ROI uses 2.20."""
    db_path = tmp_path / "test.db"
    monkeypatch.setattr("backend.papertrade_scope.SMALL_BANKROLL_THRESHOLD_EUR", 0.0)
    with sqlite3.connect(str(db_path)) as conn:
        _create_base_schema(conn)
        ensure_paper_bets_schema(conn)
        ensure_bankroll_schema(conn)
        conn.execute(
            """
            INSERT INTO paper_bets (snapshot_date, fixture_id, market_id, market_name, selection,
                bookmaker_exec_id, bookmaker_exec_name, odd_exec, fair_odds, edge, ev_market,
                kickoff_utc, status_at_pick, picked_at_utc, stake, stake_eur, bankroll_at_pick_eur,
                execution_status, executed_odds)
            VALUES ('2026-04-05', 9001, 1, 'Match Winner', 'Home', 11, '1xBet', 2.10, 2.0, 0.1, 0.1,
                '2026-04-05T15:30:00+00:00', 'NS', '2026-04-05T10:00:00Z', 0.03, 0.54, 18.0,
                'executed', 2.20)
            """
        )
        conn.execute(
            "INSERT INTO fixtures_results (fixture_id, status, goals_home, goals_away, kickoff_utc) VALUES (9001, 'FT', 2, 1, '2026-04-05T15:30:00+00:00')"
        )
        conn.commit()
        settle_pending_bets(conn)
        bal = get_current_bankroll_eur(conn)
        # Win: 0.54 * (2.20 - 1) = 0.648
        assert abs(bal - 18.648) < 1e-3


def test_legacy_bet_no_execution_status(tmp_path, monkeypatch):
    """Bet with execution_status=NULL (legacy) — treated as executed."""
    db_path = tmp_path / "test.db"
    monkeypatch.setattr("backend.papertrade_scope.SMALL_BANKROLL_THRESHOLD_EUR", 0.0)
    with sqlite3.connect(str(db_path)) as conn:
        _create_base_schema(conn)
        ensure_paper_bets_schema(conn)
        ensure_bankroll_schema(conn)
        # Explicitly set execution_status=NULL to simulate a pre-feature legacy bet
        conn.execute(
            """
            INSERT INTO paper_bets (snapshot_date, fixture_id, market_id, market_name, selection,
                bookmaker_exec_id, bookmaker_exec_name, odd_exec, fair_odds, edge, ev_market,
                kickoff_utc, status_at_pick, picked_at_utc, stake, stake_eur, bankroll_at_pick_eur,
                execution_status)
            VALUES ('2026-04-05', 9001, 1, 'Match Winner', 'Home', 11, '1xBet', 2.10, 2.0, 0.1, 0.1,
                '2026-04-05T15:30:00+00:00', 'NS', '2026-04-05T10:00:00Z', 0.03, 0.54, 18.0,
                NULL)
            """
        )
        conn.execute(
            "INSERT INTO fixtures_results (fixture_id, status, goals_home, goals_away, kickoff_utc) VALUES (9001, 'FT', 2, 1, '2026-04-05T15:30:00+00:00')"
        )
        conn.commit()
        settle_pending_bets(conn)
        bal = get_current_bankroll_eur(conn)
        # Legacy bet with stake_eur → should generate ledger entry (NULL exec_status treated as executed)
        assert bal > 18.0


# ---------------------------------------------------------------------------
# AH quarter-line EUR ROI
# ---------------------------------------------------------------------------


def test_ah_quarter_line_eur_roi(tmp_path, monkeypatch):
    """AH -0.25 half-win/loss — roi_eur proportional to roi/stake * stake_eur."""
    db_path = tmp_path / "test.db"
    monkeypatch.setattr("backend.papertrade_scope.SMALL_BANKROLL_THRESHOLD_EUR", 0.0)
    with sqlite3.connect(str(db_path)) as conn:
        _create_base_schema(conn)
        ensure_paper_bets_schema(conn)
        ensure_bankroll_schema(conn)
        conn.execute(
            """
            INSERT INTO paper_bets (snapshot_date, fixture_id, market_id, market_name, selection,
                bookmaker_exec_id, bookmaker_exec_name, odd_exec, fair_odds, edge, ev_market,
                kickoff_utc, status_at_pick, picked_at_utc, stake, stake_eur, bankroll_at_pick_eur,
                execution_status)
            VALUES ('2026-04-05', 9001, 31, 'Asian Handicap', 'Home -0.25', 11, '1xBet', 1.90, 2.0, 0.1, 0.1,
                '2026-04-05T15:30:00+00:00', 'NS', '2026-04-05T10:00:00Z', 0.03, 0.54, 18.0,
                'executed')
            """
        )
        conn.execute(
            "INSERT INTO fixtures_results (fixture_id, status, goals_home, goals_away, kickoff_utc) VALUES (9001, 'FT', 1, 0, '2026-04-05T15:30:00+00:00')"
        )
        conn.commit()
        settle_pending_bets(conn)
        row = conn.execute("SELECT roi, roi_eur, stake, stake_eur FROM paper_bets WHERE fixture_id = 9001").fetchone()
        roi, roi_eur, stake, stake_eur = row
        assert roi is not None
        assert roi_eur is not None
        # Proportional: roi_eur / stake_eur ≈ roi / stake
        assert abs((roi_eur / stake_eur) - (roi / stake)) < 1e-6
