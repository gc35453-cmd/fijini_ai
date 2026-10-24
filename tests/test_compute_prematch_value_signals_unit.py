import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from backend.services.odds_snapshots_service import ensure_odds_snapshots_schema
import scripts.compute_prematch_value_signals as compute_signals


def test_validate_operational_snapshot_date_accepts_utc_today() -> None:
    now_utc = datetime(2026, 2, 22, 10, 0, tzinfo=timezone.utc)
    assert (
        compute_signals._validate_operational_snapshot_date("2026-02-22", now_utc=now_utc)
        == "2026-02-22"
    )


def test_validate_operational_snapshot_date_accepts_1_day_old() -> None:
    now_utc = datetime(2026, 2, 23, 10, 0, tzinfo=timezone.utc)
    assert (
        compute_signals._validate_operational_snapshot_date("2026-02-22", now_utc=now_utc)
        == "2026-02-22"
    )


def test_validate_operational_snapshot_date_accepts_3_day_old() -> None:
    now_utc = datetime(2026, 2, 25, 10, 0, tzinfo=timezone.utc)
    assert (
        compute_signals._validate_operational_snapshot_date("2026-02-22", now_utc=now_utc)
        == "2026-02-22"
    )


def test_validate_operational_snapshot_date_rejects_stale_snapshot() -> None:
    now_utc = datetime(2026, 2, 26, 10, 0, tzinfo=timezone.utc)
    with pytest.raises(SystemExit, match=r"Stale snapshot_date.*4 days old"):
        compute_signals._validate_operational_snapshot_date("2026-02-22", now_utc=now_utc)


def test_validate_operational_snapshot_date_rejects_future_snapshot() -> None:
    now_utc = datetime(2026, 2, 22, 10, 0, tzinfo=timezone.utc)
    with pytest.raises(SystemExit, match=r"in the future"):
        compute_signals._validate_operational_snapshot_date("2026-02-23", now_utc=now_utc)


def test_validate_operational_snapshot_date_rejects_invalid_format() -> None:
    now_utc = datetime(2026, 2, 22, 10, 0, tzinfo=timezone.utc)
    with pytest.raises(SystemExit, match=r"Expected YYYY-MM-DD"):
        compute_signals._validate_operational_snapshot_date("21-02-2026", now_utc=now_utc)


def _create_fixtures_results_schema(conn: sqlite3.Connection) -> None:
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
        )
        """
    )
    conn.commit()


def _insert_snapshot(
    conn: sqlite3.Connection,
    *,
    fixture_id: int,
    market_id: int,
    line: float | None,
    selection_key: str,
    provider_selection: str,
    bookmaker_id: int,
    odds: float,
    captured_at_utc: str,
    source: str = "api_football",
) -> None:
    conn.execute(
        """
        INSERT OR REPLACE INTO odds_snapshots (
            fixture_id,
            market_id,
            market_key,
            line,
            selection_key,
            provider_selection,
            bookmaker_id,
            bookmaker_name,
            odds,
            captured_at_utc,
            is_closing,
            source,
            raw_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            int(fixture_id),
            int(market_id),
            {
                1: "match_1x2",
                5: "ou_2_5",
                8: "btts",
                45: "corners_ou",
            }[int(market_id)],
            line,
            str(selection_key),
            str(provider_selection),
            int(bookmaker_id),
            "1xBet" if int(bookmaker_id) == 11 else "Other",
            float(odds),
            str(captured_at_utc),
            0,
            str(source),
            "{}",
        ),
    )


def _insert_legacy_signal(
    conn: sqlite3.Connection,
    *,
    snapshot_date: str,
    fixture_id: int,
    market_id: int,
    selection: str,
    odd_exec: float,
    odd_ref: float | None = None,
    p_ref_raw: float | None = None,
    note: str = "missing baseline odds for no-vig (bookmaker_id=4)",
) -> None:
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
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL, NULL, NULL, NULL, ?, ?)
        """,
        (
            str(snapshot_date),
            int(fixture_id),
            78,
            2025,
            "2026-02-18T19:30:00Z",
            "Legacy Home",
            "Legacy Away",
            "NS",
            None,
            None,
            int(market_id),
            {
                1: "Match Winner",
                5: "Goals Over/Under",
                8: "Both Teams Score",
                45: "Corners Over/Under",
            }[int(market_id)],
            str(selection),
            4,
            "LegacyBook",
            11,
            "1xBet",
            odd_ref,
            float(odd_exec),
            p_ref_raw,
            "2026-02-18T00:00:00Z",
            str(note),
        ),
    )


def test_get_latest_snapshot_date_reads_odds_snapshots_with_stage_b_filters() -> None:
    conn = sqlite3.connect(":memory:")
    ensure_odds_snapshots_schema(conn)

    _insert_snapshot(
        conn,
        fixture_id=9001,
        market_id=5,
        line=2.5,
        selection_key="over",
        provider_selection="Over 2.5",
        bookmaker_id=11,
        odds=1.90,
        captured_at_utc="2026-02-18T10:00:00Z",
        source="api_football",
    )
    _insert_snapshot(
        conn,
        fixture_id=9001,
        market_id=8,
        line=None,
        selection_key="yes",
        provider_selection="Yes",
        bookmaker_id=11,
        odds=1.85,
        captured_at_utc="2026-02-18T11:00:00Z",
        source="api_football",
    )

    # Ignored by bookmaker filter.
    _insert_snapshot(
        conn,
        fixture_id=9002,
        market_id=5,
        line=2.5,
        selection_key="over",
        provider_selection="Over 2.5",
        bookmaker_id=4,
        odds=1.95,
        captured_at_utc="2026-02-19T01:00:00Z",
        source="api_football",
    )
    # Ignored by source filter.
    _insert_snapshot(
        conn,
        fixture_id=9003,
        market_id=5,
        line=2.5,
        selection_key="over",
        provider_selection="Over 2.5",
        bookmaker_id=11,
        odds=1.97,
        captured_at_utc="2026-02-19T02:00:00Z",
        source="other_source",
    )
    # Ignored by market filter (market 99 is not a target market).
    conn.execute(
        """
        INSERT OR REPLACE INTO odds_snapshots (
            fixture_id, market_id, market_key, line, selection_key, provider_selection,
            bookmaker_id, bookmaker_name, odds, captured_at_utc, is_closing, source, raw_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            9004,
            99,
            "unknown_market",
            4.5,
            "over",
            "Over 4.5",
            11,
            "1xBet",
            1.88,
            "2026-02-19T03:00:00Z",
            0,
            "api_football",
            "{}",
        ),
    )
    conn.commit()

    latest = compute_signals.get_latest_snapshot_date(conn, exec_book_ids=(11,), source="api_football")
    assert latest == "2026-02-18"


def test_compute_stage_b_model_based_upsert_populates_non_null_value_fields_for_ns(monkeypatch) -> None:
    conn = sqlite3.connect(":memory:")
    ensure_odds_snapshots_schema(conn)
    _create_fixtures_results_schema(conn)

    snapshot_date = "2026-02-18"
    fixture_id = 1388506

    conn.execute(
        """
        INSERT INTO fixtures_results (
            fixture_id, league_id, season, kickoff_utc, home_team, away_team,
            status, goals_home, goals_away, updated_at_utc
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            fixture_id,
            78,
            2025,
            "2026-02-18T19:30:00Z",
            "Alpha",
            "Beta",
            "NS",
            None,
            None,
            "2026-02-18T00:00:00Z",
        ),
    )
    # Out-of-scope fixture (wrong league) should not be processed.
    conn.execute(
        """
        INSERT INTO fixtures_results (
            fixture_id, league_id, season, kickoff_utc, home_team, away_team,
            status, goals_home, goals_away, updated_at_utc
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            999999,
            39,
            2025,
            "2026-02-18T20:00:00Z",
            "X",
            "Y",
            "NS",
            None,
            None,
            "2026-02-18T00:00:00Z",
        ),
    )

    # In-scope snapshot rows for Stage-B fixture discovery (markets 1/5/8/45).
    _insert_snapshot(
        conn,
        fixture_id=fixture_id,
        market_id=1,
        line=None,
        selection_key="home",
        provider_selection="Home",
        bookmaker_id=11,
        odds=2.05,
        captured_at_utc="2026-02-18T12:00:00Z",
    )
    _insert_snapshot(
        conn,
        fixture_id=fixture_id,
        market_id=5,
        line=2.5,
        selection_key="over",
        provider_selection="Over 2.5",
        bookmaker_id=11,
        odds=1.93,
        captured_at_utc="2026-02-18T12:00:00Z",
    )
    _insert_snapshot(
        conn,
        fixture_id=fixture_id,
        market_id=8,
        line=None,
        selection_key="yes",
        provider_selection="Yes",
        bookmaker_id=11,
        odds=1.84,
        captured_at_utc="2026-02-18T12:00:00Z",
    )
    _insert_snapshot(
        conn,
        fixture_id=fixture_id,
        market_id=45,
        line=9.5,
        selection_key="over",
        provider_selection="Over 9.5",
        bookmaker_id=11,
        odds=1.91,
        captured_at_utc="2026-02-18T12:00:00Z",
    )
    # Out-of-scope snapshot rows on same date.
    _insert_snapshot(
        conn,
        fixture_id=999999,
        market_id=5,
        line=2.5,
        selection_key="over",
        provider_selection="Over 2.5",
        bookmaker_id=11,
        odds=1.99,
        captured_at_utc="2026-02-18T12:00:00Z",
    )
    conn.commit()

    def fake_build_value_report(
        conn: sqlite3.Connection,
        *,
        fixture_id: int,
        bookmaker_id: int,
        source: str,
        prefer_is_closing: bool,
        min_prob: float,
    ) -> dict:
        assert fixture_id == 1388506
        assert bookmaker_id == 11
        assert source == "api_football"
        assert prefer_is_closing is False
        assert min_prob == 0.0

        return {
            "items": [
                {
                    "market_id": 1,
                    "line": None,
                    "selection_key": "home",
                    "provider_selection": "Home",
                    "odds": 2.05,
                    "model_prob": 0.51,
                    "ev": 0.0455,
                    "reason": "recommend: test",
                },
                {
                    "market_id": 5,
                    "line": 2.5,
                    "selection_key": "over",
                    "provider_selection": "Over 2.5",
                    "odds": 1.93,
                    "model_prob": 0.56,
                    "ev": 0.0808,
                    "reason": "recommend: test",
                },
                {
                    "market_id": 8,
                    "line": None,
                    "selection_key": "yes",
                    "provider_selection": "Yes",
                    "odds": 1.84,
                    "model_prob": None,
                    "ev": None,
                    "reason": "fallback: test",
                },
                {
                    "market_id": 45,
                    "line": 9.5,
                    "selection_key": "over",
                    "provider_selection": "Over 9.5",
                    "odds": 1.91,
                    "model_prob": 0.55,
                    "ev": 0.0505,
                    "reason": "recommend: test",
                },
            ]
        }

    monkeypatch.setattr(compute_signals, "build_value_report", fake_build_value_report)

    summary = compute_signals.compute_and_upsert(
        conn,
        snapshot_date=snapshot_date,
        exec_book_ids=(11,),
        source="api_football",
    )
    assert summary["snapshot_date"] == snapshot_date
    assert summary["fixtures_seen"] == 1
    assert summary["rows_upserted"] == 4
    assert summary["rows_backfilled"] == 0

    rows = conn.execute(
        """
        SELECT
            fixture_id,
            status,
            market_id,
            selection,
            bookmaker_ref_id,
            bookmaker_ref_name,
            bookmaker_exec_id,
            bookmaker_exec_name,
            odd_ref,
            fair_odds,
            edge,
            ev_market,
            note
        FROM prematch_value_signals
        WHERE snapshot_date = ?
        ORDER BY market_id ASC
        """,
        (snapshot_date,),
    ).fetchall()
    assert len(rows) == 4

    selections = {row[3] for row in rows}
    assert selections == {"Home", "Over 2.5", "Yes", "Over 9.5"}

    for row in rows:
        assert row[0] == fixture_id
        assert row[1] == "NS"
        assert row[4] == 11
        assert row[5] == "1xBet"
        assert row[6] == 11
        assert row[7] == "1xBet"
        assert row[8] is None
        assert row[9] is not None
        assert row[10] is not None
        assert row[11] is not None
        assert "stage-b: model EV (no ref bookmaker)" in str(row[12])

    coverage_rows = conn.execute(
        """
        SELECT
            market_id,
            COUNT(*) AS total,
            SUM(CASE WHEN p_ref_novig IS NOT NULL THEN 1 ELSE 0 END) AS con_ref
        FROM prematch_value_signals
        WHERE snapshot_date = ?
          AND market_id IN (1, 5, 8)
        GROUP BY market_id
        ORDER BY market_id ASC
        """,
        (snapshot_date,),
    ).fetchall()
    assert [int(row[0]) for row in coverage_rows] == [1, 5, 8]
    for row in coverage_rows:
        assert int(row[1]) == int(row[2])


def test_compute_backfills_legacy_null_p_ref_novig_for_markets_1_5_8() -> None:
    conn = sqlite3.connect(":memory:")
    ensure_odds_snapshots_schema(conn)
    _create_fixtures_results_schema(conn)
    compute_signals.ensure_schema(conn)

    snapshot_date = "2026-02-18"
    _insert_legacy_signal(conn, snapshot_date=snapshot_date, fixture_id=777001, market_id=1, selection="Home", odd_exec=2.40)
    _insert_legacy_signal(conn, snapshot_date=snapshot_date, fixture_id=777001, market_id=1, selection="Draw", odd_exec=3.20)
    _insert_legacy_signal(conn, snapshot_date=snapshot_date, fixture_id=777001, market_id=1, selection="Away", odd_exec=3.00)
    _insert_legacy_signal(conn, snapshot_date=snapshot_date, fixture_id=777002, market_id=5, selection="Over 2.5", odd_exec=1.21)
    _insert_legacy_signal(conn, snapshot_date=snapshot_date, fixture_id=777002, market_id=5, selection="Under 2.5", odd_exec=3.58)
    _insert_legacy_signal(
        conn,
        snapshot_date=snapshot_date,
        fixture_id=777003,
        market_id=8,
        selection="Yes",
        odd_exec=1.70,
        p_ref_raw=0.60,
    )
    _insert_legacy_signal(conn, snapshot_date=snapshot_date, fixture_id=777003, market_id=8, selection="No", odd_exec=2.05)
    conn.commit()

    summary = compute_signals.compute_and_upsert(
        conn,
        snapshot_date=snapshot_date,
        exec_book_ids=(11,),
    )
    assert summary["rows_upserted"] == 0
    assert summary["rows_backfilled"] == 7

    coverage_rows = conn.execute(
        """
        SELECT
            market_id,
            COUNT(*) AS total,
            SUM(CASE WHEN p_ref_novig IS NOT NULL THEN 1 ELSE 0 END) AS con_ref
        FROM prematch_value_signals
        WHERE market_id IN (1, 5, 8)
        GROUP BY market_id
        ORDER BY market_id ASC
        """
    ).fetchall()
    assert [int(row[0]) for row in coverage_rows] == [1, 5, 8]
    for row in coverage_rows:
        assert int(row[1]) == int(row[2])

    market5_rows = conn.execute(
        """
        SELECT selection, p_ref_novig
        FROM prematch_value_signals
        WHERE fixture_id = 777002
          AND market_id = 5
        ORDER BY selection ASC
        """
    ).fetchall()
    assert len(market5_rows) == 2
    total_market5 = float(sum(float(row[1]) for row in market5_rows))
    assert abs(total_market5 - 1.0) < 1e-9


def _prepare_multi_exec_fixture(conn: sqlite3.Connection, *, fixture_id: int, snapshot_date: str) -> None:
    ensure_odds_snapshots_schema(conn)
    _create_fixtures_results_schema(conn)

    conn.execute(
        """
        INSERT INTO fixtures_results (
            fixture_id, league_id, season, kickoff_utc, home_team, away_team,
            status, goals_home, goals_away, updated_at_utc
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            fixture_id,
            78,
            2025,
            "2026-02-18T19:30:00Z",
            "Alpha",
            "Beta",
            "NS",
            None,
            None,
            "2026-02-18T00:00:00Z",
        ),
    )
    conn.commit()


def _insert_m5_snapshot(
    conn: sqlite3.Connection,
    *,
    fixture_id: int,
    bookmaker_id: int,
    odds: float,
    source: str = "api_football",
    captured_at_utc: str = "2026-02-18T12:00:00Z",
) -> None:
    _insert_snapshot(
        conn,
        fixture_id=fixture_id,
        market_id=5,
        line=2.5,
        selection_key="over",
        provider_selection="Over 2.5",
        bookmaker_id=bookmaker_id,
        odds=odds,
        captured_at_utc=captured_at_utc,
        source=source,
    )


def test_compute_and_upsert_writes_one_row_per_exec_bookmaker(monkeypatch) -> None:
    conn = sqlite3.connect(":memory:")
    fixture_id = 2000001
    snapshot_date = "2026-02-18"
    _prepare_multi_exec_fixture(conn, fixture_id=fixture_id, snapshot_date=snapshot_date)
    # 11 lives on api_football; 100 lives on betfair_exchange.
    _insert_m5_snapshot(conn, fixture_id=fixture_id, bookmaker_id=11, odds=1.93, source="api_football")
    _insert_m5_snapshot(conn, fixture_id=fixture_id, bookmaker_id=100, odds=1.98, source="betfair_exchange")

    calls: list[tuple[int, str]] = []

    def fake_build_value_report(conn, *, fixture_id, bookmaker_id, source, prefer_is_closing, min_prob):
        calls.append((int(bookmaker_id), str(source)))
        odds_by_bookmaker = {11: 1.93, 100: 1.98}
        if int(bookmaker_id) not in odds_by_bookmaker:
            return {"items": []}
        return {
            "items": [
                {
                    "market_id": 5,
                    "line": 2.5,
                    "selection_key": "over",
                    "provider_selection": "Over 2.5",
                    "odds": odds_by_bookmaker[int(bookmaker_id)],
                    "model_prob": 0.55,
                    "ev": 0.05,
                    "reason": "recommend: test",
                }
            ]
        }

    monkeypatch.setattr(compute_signals, "build_value_report", fake_build_value_report)

    summary = compute_signals.compute_and_upsert(
        conn,
        snapshot_date=snapshot_date,
        exec_book_ids=(100, 11),
        source="api_football",
    )
    assert summary["fixtures_seen"] == 1
    assert summary["rows_upserted"] == 2
    # Each exec_id called with its mapped source.
    assert sorted(calls) == [(11, "api_football"), (100, "betfair_exchange")]

    rows = conn.execute(
        """
        SELECT bookmaker_exec_id, bookmaker_exec_name, odd_exec
        FROM prematch_value_signals
        WHERE snapshot_date = ?
          AND fixture_id = ?
          AND market_id = 5
          AND selection = 'Over 2.5'
        ORDER BY bookmaker_exec_id ASC
        """,
        (snapshot_date, fixture_id),
    ).fetchall()
    assert len(rows) == 2
    assert rows[0][0] == 11
    assert rows[0][1] == "1xBet"
    assert abs(float(rows[0][2]) - 1.93) < 1e-9
    assert rows[1][0] == 100
    assert rows[1][1] == "Betfair Exchange"
    assert abs(float(rows[1][2]) - 1.98) < 1e-9


def test_compute_and_upsert_skips_exec_bookmaker_with_no_items(monkeypatch) -> None:
    conn = sqlite3.connect(":memory:")
    fixture_id = 2000002
    snapshot_date = "2026-02-18"
    _prepare_multi_exec_fixture(conn, fixture_id=fixture_id, snapshot_date=snapshot_date)
    # Only 1xBet has an odds snapshot — fixture_meta must still discover the fixture.
    _insert_m5_snapshot(conn, fixture_id=fixture_id, bookmaker_id=11, odds=1.93)

    def fake_build_value_report(conn, *, fixture_id, bookmaker_id, source, prefer_is_closing, min_prob):
        if int(bookmaker_id) == 11:
            return {
                "items": [
                    {
                        "market_id": 5,
                        "line": 2.5,
                        "selection_key": "over",
                        "provider_selection": "Over 2.5",
                        "odds": 1.93,
                        "model_prob": 0.55,
                        "ev": 0.05,
                        "reason": "recommend: test",
                    }
                ]
            }
        # Betfair has no items for this fixture — must be skipped silently.
        return {"items": []}

    monkeypatch.setattr(compute_signals, "build_value_report", fake_build_value_report)

    summary = compute_signals.compute_and_upsert(
        conn,
        snapshot_date=snapshot_date,
        exec_book_ids=(100, 11),
        source="api_football",
    )
    assert summary["rows_upserted"] == 1

    rows = conn.execute(
        """
        SELECT bookmaker_exec_id
        FROM prematch_value_signals
        WHERE snapshot_date = ?
          AND fixture_id = ?
        """,
        (snapshot_date, fixture_id),
    ).fetchall()
    assert [int(r[0]) for r in rows] == [11]


def test_compute_and_upsert_fallback_ref_matches_current_exec_id(monkeypatch) -> None:
    conn = sqlite3.connect(":memory:")
    fixture_id = 2000003
    snapshot_date = "2026-02-18"
    _prepare_multi_exec_fixture(conn, fixture_id=fixture_id, snapshot_date=snapshot_date)
    _insert_m5_snapshot(conn, fixture_id=fixture_id, bookmaker_id=100, odds=1.98, source="betfair_exchange")

    def fake_build_value_report(conn, *, fixture_id, bookmaker_id, source, prefer_is_closing, min_prob):
        if int(bookmaker_id) == 100:
            return {
                "items": [
                    {
                        "market_id": 5,
                        "line": 2.5,
                        "selection_key": "over",
                        "provider_selection": "Over 2.5",
                        "odds": 1.98,
                        "model_prob": 0.55,
                        "ev": 0.05,
                        "reason": "recommend: test",
                    }
                ]
            }
        return {"items": []}

    monkeypatch.setattr(compute_signals, "build_value_report", fake_build_value_report)
    # No Pinnacle data → fallback path must fire.
    monkeypatch.setattr(
        compute_signals,
        "load_pinnacle_devigged_probs",
        lambda *args, **kwargs: {},
    )

    summary = compute_signals.compute_and_upsert(
        conn,
        snapshot_date=snapshot_date,
        exec_book_ids=(100,),
        source="api_football",
    )
    assert summary["rows_upserted"] == 1
    assert summary["rows_with_pinnacle_ref"] == 0

    row = conn.execute(
        """
        SELECT bookmaker_ref_id, bookmaker_ref_name, bookmaker_exec_id, bookmaker_exec_name, note
        FROM prematch_value_signals
        WHERE snapshot_date = ?
          AND fixture_id = ?
        """,
        (snapshot_date, fixture_id),
    ).fetchone()
    assert row is not None
    # Fallback branch must reflect the current exec_id (100), NOT the hardcoded 11.
    assert int(row[0]) == 100
    assert row[1] == "Betfair Exchange"
    assert int(row[2]) == 100
    assert row[3] == "Betfair Exchange"
    assert compute_signals.STAGE_B_NOTE in str(row[4])


def test_compute_and_upsert_discovers_fixture_with_only_betfair_snapshot(monkeypatch) -> None:
    """Fixture with ONLY (100, betfair_exchange) snapshot must enter the scope
    and produce a bookmaker_exec_id=100 row, even though no 1xBet snapshot exists."""
    conn = sqlite3.connect(":memory:")
    fixture_id = 2000004
    snapshot_date = "2026-02-18"
    _prepare_multi_exec_fixture(conn, fixture_id=fixture_id, snapshot_date=snapshot_date)
    # Only Betfair snapshot on betfair_exchange; NO 1xBet rows at all.
    _insert_m5_snapshot(
        conn,
        fixture_id=fixture_id,
        bookmaker_id=100,
        odds=2.05,
        source="betfair_exchange",
    )

    calls: list[tuple[int, str]] = []

    def fake_build_value_report(conn, *, fixture_id, bookmaker_id, source, prefer_is_closing, min_prob):
        calls.append((int(bookmaker_id), str(source)))
        if int(bookmaker_id) == 100:
            assert source == "betfair_exchange"
            return {
                "items": [
                    {
                        "market_id": 5,
                        "line": 2.5,
                        "selection_key": "over",
                        "provider_selection": "Over 2.5",
                        "odds": 2.05,
                        "model_prob": 0.52,
                        "ev": 0.066,
                        "reason": "recommend: test",
                    }
                ]
            }
        # 1xBet has no items — silently skipped.
        return {"items": []}

    monkeypatch.setattr(compute_signals, "build_value_report", fake_build_value_report)

    summary = compute_signals.compute_and_upsert(
        conn,
        snapshot_date=snapshot_date,
        exec_book_ids=(100,),
        source="api_football",
    )
    assert summary["fixtures_seen"] == 1
    assert summary["rows_upserted"] == 1
    assert (100, "betfair_exchange") in calls

    rows = conn.execute(
        """
        SELECT bookmaker_exec_id, bookmaker_exec_name, odd_exec
        FROM prematch_value_signals
        WHERE snapshot_date = ?
          AND fixture_id = ?
        """,
        (snapshot_date, fixture_id),
    ).fetchall()
    assert len(rows) == 1
    assert int(rows[0][0]) == 100
    assert rows[0][1] == "Betfair Exchange"
    assert abs(float(rows[0][2]) - 2.05) < 1e-9


def test_get_latest_snapshot_date_mixed_source_pair_union() -> None:
    """get_latest_snapshot_date must accept the UNION of (bookmaker_id, source) pairs
    so that 11/api_football and 100/betfair_exchange both count toward MAX(captured_at_utc)."""
    conn = sqlite3.connect(":memory:")
    ensure_odds_snapshots_schema(conn)

    # 1xBet on api_football — older.
    _insert_snapshot(
        conn,
        fixture_id=9501,
        market_id=5,
        line=2.5,
        selection_key="over",
        provider_selection="Over 2.5",
        bookmaker_id=11,
        odds=1.90,
        captured_at_utc="2026-04-10T10:00:00Z",
        source="api_football",
    )
    # Betfair on betfair_exchange — newer; must win when pair (100, betfair_exchange) is honored.
    _insert_snapshot(
        conn,
        fixture_id=9502,
        market_id=5,
        line=2.5,
        selection_key="over",
        provider_selection="Over 2.5",
        bookmaker_id=100,
        odds=2.01,
        captured_at_utc="2026-04-12T09:00:00Z",
        source="betfair_exchange",
    )
    # Would dominate if source filter was naive (100 on api_football) — must be IGNORED
    # because 100 is mapped to betfair_exchange.
    _insert_snapshot(
        conn,
        fixture_id=9503,
        market_id=5,
        line=2.5,
        selection_key="over",
        provider_selection="Over 2.5",
        bookmaker_id=100,
        odds=2.10,
        captured_at_utc="2026-04-20T09:00:00Z",
        source="api_football",
    )
    # Would dominate if source filter was naive (11 on betfair_exchange) — must be IGNORED.
    _insert_snapshot(
        conn,
        fixture_id=9504,
        market_id=5,
        line=2.5,
        selection_key="over",
        provider_selection="Over 2.5",
        bookmaker_id=11,
        odds=1.88,
        captured_at_utc="2026-04-21T09:00:00Z",
        source="betfair_exchange",
    )
    conn.commit()

    latest = compute_signals.get_latest_snapshot_date(
        conn,
        exec_book_ids=(11, 100),
        source="api_football",
    )
    assert latest == "2026-04-12"


def test_compute_and_upsert_pinnacle_ref_stays_api_football_when_exec_is_betfair(monkeypatch) -> None:
    """When the execution bookmaker is Betfair (betfair_exchange), Pinnacle sharp-reference
    odds must still be loaded from api_football, not from betfair_exchange."""
    conn = sqlite3.connect(":memory:")
    fixture_id = 2000005
    snapshot_date = "2026-02-18"
    _prepare_multi_exec_fixture(conn, fixture_id=fixture_id, snapshot_date=snapshot_date)
    _insert_m5_snapshot(
        conn,
        fixture_id=fixture_id,
        bookmaker_id=100,
        odds=2.05,
        source="betfair_exchange",
    )

    pinnacle_source_calls: list[str] = []

    def fake_load_pinnacle(conn_arg, fid, source=compute_signals.SOURCE_ACTIVE):
        pinnacle_source_calls.append(str(source))
        # Return empty — this test is only about the source argument, not the payload.
        return {}

    monkeypatch.setattr(compute_signals, "load_pinnacle_devigged_probs", fake_load_pinnacle)

    def fake_build_value_report(conn, *, fixture_id, bookmaker_id, source, prefer_is_closing, min_prob):
        if int(bookmaker_id) == 100:
            return {
                "items": [
                    {
                        "market_id": 5,
                        "line": 2.5,
                        "selection_key": "over",
                        "provider_selection": "Over 2.5",
                        "odds": 2.05,
                        "model_prob": 0.52,
                        "ev": 0.066,
                        "reason": "recommend: test",
                    }
                ]
            }
        return {"items": []}

    monkeypatch.setattr(compute_signals, "build_value_report", fake_build_value_report)

    compute_signals.compute_and_upsert(
        conn,
        snapshot_date=snapshot_date,
        exec_book_ids=(100,),
        source="api_football",
    )

    # Pinnacle helper must have been called EXACTLY with api_football, never with
    # betfair_exchange (Betfair has no Pinnacle odds in odds_snapshots).
    assert pinnacle_source_calls, "load_pinnacle_devigged_probs was never called"
    assert all(src == compute_signals.REF_BOOKMAKER_SOURCE for src in pinnacle_source_calls)
    assert all(src == "api_football" for src in pinnacle_source_calls)
