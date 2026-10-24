"""Unit tests for scripts.run_betfair_shadow_scanner — mocks only, no real network."""

from __future__ import annotations

import json
import sqlite3
import sys
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _install_fake_betfairlightweight() -> None:
    pkg = types.ModuleType("betfairlightweight")
    pkg.APIClient = MagicMock(name="APIClient")  # type: ignore[attr-defined]
    filters_mod = types.ModuleType("betfairlightweight.filters")
    filters_mod.market_filter = lambda **kw: {"filter": kw}  # type: ignore[attr-defined]
    filters_mod.price_projection = lambda price_data=None: {  # type: ignore[attr-defined]
        "price_data": list(price_data or [])
    }
    pkg.filters = filters_mod  # type: ignore[attr-defined]
    sys.modules.setdefault("betfairlightweight", pkg)
    sys.modules.setdefault("betfairlightweight.filters", filters_mod)


_install_fake_betfairlightweight()

from scripts import run_betfair_shadow_scanner as scanner_mod  # noqa: E402
from scripts.run_betfair_shadow_scanner import (  # noqa: E402
    APP_KEY_TYPE,
    EXCLUDED_LEAGUE_IDS,
    FORBIDDEN_METHODS,
    MIN_LOOP_INTERVAL_SEC,
    PROTECTED_EXISTING_TABLES,
    ScannerConfig,
    ScannerStats,
    ShadowScanner,
    ensure_schema,
    guardrail_eligible,
)

# ---------------------------------------------------------------------------
# Fake Betfair object builders
# ---------------------------------------------------------------------------


def _runner_obj(
    *, selection_id, name, back_price, back_size, lay_price, lay_size, status="ACTIVE"
):
    r = MagicMock()
    r.selection_id = selection_id
    r.status = status
    ex = MagicMock()
    ex.available_to_back = (
        [MagicMock(price=back_price, size=back_size)] if back_price else []
    )
    ex.available_to_lay = (
        [MagicMock(price=lay_price, size=lay_size)] if lay_price else []
    )
    r.ex = ex
    r.last_price_traded = None
    return r


def _catalogue_obj(
    *,
    market_id,
    market_type,
    event_id,
    event_name,
    comp_id,
    comp_name,
    market_start,
    runners,
):
    cat = MagicMock()
    cat.market_id = market_id
    cat.description = MagicMock(market_type=market_type)
    cat.event = MagicMock()
    cat.event.id = event_id
    cat.event.name = event_name
    cat.competition = MagicMock()
    cat.competition.id = comp_id
    cat.competition.name = comp_name
    cat.market_start_time = market_start
    cat.runners = [
        MagicMock(selection_id=r.selection_id, runner_name=name) for r, name in runners
    ]
    return cat


def _book_obj(*, market_id, runners, status="OPEN", total_matched=500.0):
    b = MagicMock()
    b.market_id = market_id
    b.runners = runners
    b.status = status
    b.total_matched = total_matched
    return b


def _competition_obj(comp_id, name):
    c = MagicMock()
    c.competition.id = comp_id
    c.competition.name = name
    return c


def _build_fake_client(*, competitions, catalogues, books):
    client = MagicMock()
    client.betting.list_competitions.return_value = competitions
    client.betting.list_market_catalogue.return_value = catalogues
    client.betting.list_market_book.return_value = books
    return client


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


@pytest.fixture()
def conn(tmp_path: Path) -> sqlite3.Connection:
    db = tmp_path / "shadow_test.db"
    c = sqlite3.connect(db)
    # Seed a couple of protected existing tables we must never touch
    c.executescript("""
        CREATE TABLE paper_bets (id INTEGER PRIMARY KEY, x INTEGER);
        CREATE TABLE shadow_bets (id INTEGER PRIMARY KEY, x INTEGER);
        CREATE TABLE bankroll_ledger (id INTEGER PRIMARY KEY, x INTEGER);
        CREATE TABLE prematch_value_signals (id INTEGER PRIMARY KEY, x INTEGER);
        CREATE TABLE odds_snapshots (
            id INTEGER PRIMARY KEY, fixture_id INTEGER, market_id INTEGER,
            market_key TEXT, line REAL, selection_key TEXT, provider_selection TEXT,
            bookmaker_id INTEGER, bookmaker_name TEXT, odds REAL, odds_hash TEXT,
            captured_at_utc TEXT, is_closing INTEGER, source TEXT, raw_json TEXT
        );
        CREATE TABLE fixtures_results (
            fixture_id INTEGER PRIMARY KEY, league_id INTEGER, season INTEGER,
            kickoff_utc TEXT, home_team TEXT, away_team TEXT, status TEXT,
            goals_home INTEGER, goals_away INTEGER, updated_at_utc TEXT
        );
        INSERT INTO paper_bets (id, x) VALUES (1, 100);
        INSERT INTO bankroll_ledger (id, x) VALUES (1, 200);
        """)
    c.commit()
    return c


# ---------------------------------------------------------------------------
# Schema tests
# ---------------------------------------------------------------------------


def test_schema_creates_only_opportunity_tables(conn: sqlite3.Connection) -> None:
    before = {
        r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    created = ensure_schema(conn)
    after = {
        r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    new = after - before
    # Every new table starts with opportunity_ (sqlite_sequence is a system table
    # auto-created by AUTOINCREMENT and is not a write target)
    new_non_system = {n for n in new if n != "sqlite_sequence"}
    assert all(name.startswith("opportunity_") for name in new_non_system), new
    # All protected tables are still present and untouched
    for t in ("paper_bets", "shadow_bets", "bankroll_ledger", "prematch_value_signals"):
        assert t in after
    # Returned list matches DB state (filtered to opportunity_*)
    assert set(created) == {n for n in after if n.startswith("opportunity_")}
    # Sanity: no opportunity_* tables existed before
    assert not any(n.startswith("opportunity_") for n in before)


def test_schema_check_constraint_blocks_confirmable_delayed(
    conn: sqlite3.Connection,
) -> None:
    ensure_schema(conn)
    # Insert with is_confirmable=1 and app_key_type='delayed' must fail
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("""
            INSERT INTO opportunity_candidates
              (run_id, first_seen_at_utc, last_seen_at_utc, status, market_id, market_key,
               selection_key, offered_odds, app_key_type, is_confirmable)
            VALUES (1, '2026-05-15T00:00:00Z', '2026-05-15T00:00:00Z', 'X', 1, 'match_1x2',
                    'home', 2.10, 'delayed', 1)
            """)


def test_protected_tables_untouched_after_smoke(conn: sqlite3.Connection) -> None:
    ensure_schema(conn)
    # Run a no-op (empty Betfair feed) and verify protected tables intact
    cfg = ScannerConfig(mode="CAPTURE_ONLY", duration_sec=0)
    client = _build_fake_client(competitions=[], catalogues=[], books=[])
    scanner = ShadowScanner(conn, cfg, client=client)
    run_id = scanner.create_run()
    scanner.finalize_run(run_id, "SHADOW_CAPTURE_OK", {"x": 1})
    rows = conn.execute("SELECT COUNT(*) FROM paper_bets").fetchone()[0]
    assert rows == 1
    rows = conn.execute("SELECT COUNT(*) FROM bankroll_ledger").fetchone()[0]
    assert rows == 1


# ---------------------------------------------------------------------------
# Guardrail tests
# ---------------------------------------------------------------------------


CFG_DEFAULTS = ScannerConfig(mode="CAPTURE_ONLY", duration_sec=0, loop_interval_sec=30)


@pytest.mark.parametrize(
    "market_status,runner_status,back_size,odds,edge,minutes,league,expected_reason",
    [
        ("SUSPENDED", "ACTIVE", 150, 2.0, 0.07, 60, 78, "market_not_open"),
        ("OPEN", "REMOVED", 150, 2.0, 0.07, 60, 78, "runner_not_active"),
        ("OPEN", "ACTIVE", 50, 2.0, 0.07, 60, 78, "back_size_below_min"),
        ("OPEN", "ACTIVE", 150, 1.20, 0.07, 60, 78, "odds_below_min"),
        ("OPEN", "ACTIVE", 150, 7.0, 0.07, 60, 78, "odds_above_max"),
        ("OPEN", "ACTIVE", 150, 2.0, 0.04, 60, 78, "edge_below_min"),
        ("OPEN", "ACTIVE", 150, 2.0, 0.15, 60, 78, "edge_above_max"),
        ("OPEN", "ACTIVE", 150, 2.0, 0.07, 10, 78, "kickoff_too_close"),
        ("OPEN", "ACTIVE", 150, 2.0, 0.07, 60, 203, "league_excluded"),
    ],
)
def test_guardrail_blocks(
    market_status,
    runner_status,
    back_size,
    odds,
    edge,
    minutes,
    league,
    expected_reason,
) -> None:
    ok, reason = guardrail_eligible(
        market_status=market_status,
        runner_status=runner_status,
        back_size=back_size,
        offered_odds=odds,
        edge=edge,
        minutes_to_kickoff=minutes,
        league_id=league,
        cfg=CFG_DEFAULTS,
    )
    assert ok is False
    assert reason == expected_reason


def test_guardrail_passes_in_sweet_spot() -> None:
    ok, reason = guardrail_eligible(
        market_status="OPEN",
        runner_status="ACTIVE",
        back_size=150,
        offered_odds=2.5,
        edge=0.08,
        minutes_to_kickoff=120,
        league_id=78,
        cfg=CFG_DEFAULTS,
    )
    assert ok is True
    assert reason is None


def test_super_lig_excluded() -> None:
    assert 203 in EXCLUDED_LEAGUE_IDS


def test_loop_interval_min_enforced() -> None:
    with pytest.raises(ValueError, match=">= "):
        ScannerConfig(loop_interval_sec=10)


def test_invalid_mode_rejected() -> None:
    with pytest.raises(ValueError, match="unsupported mode"):
        ScannerConfig(mode="AUTO")


# ---------------------------------------------------------------------------
# Scanner behavioral tests
# ---------------------------------------------------------------------------


def _build_minimal_universe(comp_id=10, comp_name="German Bundesliga"):
    kickoff = datetime.now(timezone.utc) + timedelta(hours=6)
    runners = [
        _runner_obj(
            selection_id=1,
            name="Bayern",
            back_price=2.0,
            back_size=200.0,
            lay_price=2.02,
            lay_size=150.0,
        ),
        _runner_obj(
            selection_id=2,
            name="The Draw",
            back_price=3.5,
            back_size=120.0,
            lay_price=3.6,
            lay_size=100.0,
        ),
        _runner_obj(
            selection_id=3,
            name="Dortmund",
            back_price=4.0,
            back_size=180.0,
            lay_price=4.2,
            lay_size=120.0,
        ),
    ]
    cat_m1 = _catalogue_obj(
        market_id="1.001",
        market_type="MATCH_ODDS",
        event_id=999,
        event_name="Bayern v Dortmund",
        comp_id=comp_id,
        comp_name=comp_name,
        market_start=kickoff,
        runners=[
            (runners[0], "Bayern"),
            (runners[1], "The Draw"),
            (runners[2], "Dortmund"),
        ],
    )
    book_m1 = _book_obj(market_id="1.001", runners=runners)
    runners_ou = [
        _runner_obj(
            selection_id=10,
            name="Over 2.5 Goals",
            back_price=2.0,
            back_size=200.0,
            lay_price=2.02,
            lay_size=180.0,
        ),
        _runner_obj(
            selection_id=11,
            name="Under 2.5 Goals",
            back_price=2.0,
            back_size=150.0,
            lay_price=2.02,
            lay_size=160.0,
        ),
    ]
    cat_m5 = _catalogue_obj(
        market_id="1.002",
        market_type="OVER_UNDER_25",
        event_id=999,
        event_name="Bayern v Dortmund",
        comp_id=comp_id,
        comp_name=comp_name,
        market_start=kickoff,
        runners=[(runners_ou[0], "Over 2.5 Goals"), (runners_ou[1], "Under 2.5 Goals")],
    )
    book_m5 = _book_obj(market_id="1.002", runners=runners_ou)
    return [_competition_obj(comp_id, comp_name)], [cat_m1, cat_m5], [book_m1, book_m5]


def test_capture_only_does_not_create_candidates(conn: sqlite3.Connection) -> None:
    ensure_schema(conn)
    competitions, cats, books = _build_minimal_universe()
    client = _build_fake_client(competitions=competitions, catalogues=cats, books=books)
    cfg = ScannerConfig(mode="CAPTURE_ONLY", duration_sec=0, loop_interval_sec=30)
    scanner = ShadowScanner(conn, cfg, client=client)
    run_id = scanner.create_run()
    mapping = {10: 78}
    # Run one loop manually
    for cat, book in zip(cats, books):
        rm = {int(r.selection_id): {"name": r.runner_name} for r in cat.runners}
        scanner._process_runner(run_id, cat, book, rm, mapping)
    n_ticks = conn.execute("SELECT COUNT(*) FROM opportunity_ticks").fetchone()[0]
    n_cand = conn.execute("SELECT COUNT(*) FROM opportunity_candidates").fetchone()[0]
    assert n_ticks > 0
    assert n_cand == 0


def test_shadow_with_static_reference_creates_non_confirmable_candidate(
    conn: sqlite3.Connection,
) -> None:
    ensure_schema(conn)
    # Seed a fixture and Pinnacle reference (mild overround)
    conn.execute(
        "INSERT INTO fixtures_results (fixture_id, league_id, season, kickoff_utc, "
        "home_team, away_team, status, goals_home, goals_away) "
        "VALUES (5001, 78, 2025, ?, 'Bayern', 'Dortmund', 'NS', NULL, NULL)",
        (datetime.now(timezone.utc).isoformat(),),
    )
    # Pinnacle reference: home 1.90, draw 3.60, away 4.20 (low margin)
    ts = datetime.now(timezone.utc).isoformat()
    for sel, odds in [("home", 1.90), ("draw", 3.60), ("away", 4.20)]:
        conn.execute(
            "INSERT INTO odds_snapshots (fixture_id, market_id, market_key, line, "
            "selection_key, provider_selection, bookmaker_id, bookmaker_name, odds, "
            "odds_hash, captured_at_utc, is_closing, source, raw_json) "
            "VALUES (5001, 1, 'match_1x2', NULL, ?, ?, 4, 'Pinnacle', ?, 'h', ?, 0, 'api_football', '{}')",
            (sel, sel, odds, ts),
        )
    conn.commit()

    # Pinnacle 1.90/3.60/4.20 → home fair_prob ~0.512 (power devig).
    # Pick Betfair home = 2.12 → edge = 0.512*2.12 - 1 ≈ +8.5% (sweet spot 6-10%).
    competitions, cats, books = _build_minimal_universe()
    home_runner = books[0].runners[0]
    home_runner.ex.available_to_back = [MagicMock(price=2.12, size=200.0)]
    home_runner.ex.available_to_lay = [MagicMock(price=2.14, size=150.0)]

    client = _build_fake_client(competitions=competitions, catalogues=cats, books=books)
    cfg = ScannerConfig(
        mode="SHADOW_WITH_STATIC_REFERENCE", duration_sec=0, loop_interval_sec=30
    )
    scanner = ShadowScanner(conn, cfg, client=client)
    run_id = scanner.create_run()
    mapping = {10: 78}
    for cat, book in zip(cats, books):
        rm = {int(r.selection_id): {"name": r.runner_name} for r in cat.runners}
        scanner._process_runner(run_id, cat, book, rm, mapping)

    cands = conn.execute(
        "SELECT id, is_confirmable, reason_not_confirmable, app_key_type, edge, reference_source FROM opportunity_candidates"
    ).fetchall()
    assert len(cands) >= 1
    for c in cands:
        assert c[1] == 0, "is_confirmable must be 0 with delayed key"
        assert c[2] in {"delayed_key", "stale_reference_or_delayed_key"}
        assert c[3] == "delayed"
        assert c[5] == "pinnacle_api_football_static"


def test_betfair_never_self_reference(conn: sqlite3.Connection) -> None:
    """The scanner uses Pinnacle (api_football, bookmaker_id=4) for reference,
    never betfair_exchange against itself."""
    ensure_schema(conn)
    # Seed an api_football Pinnacle reference (the only acceptable source)
    conn.execute(
        "INSERT INTO fixtures_results (fixture_id, league_id, season, kickoff_utc, "
        "home_team, away_team, status, goals_home, goals_away) "
        "VALUES (5002, 78, 2025, ?, 'Bayern', 'Dortmund', 'NS', NULL, NULL)",
        (datetime.now(timezone.utc).isoformat(),),
    )
    ts = datetime.now(timezone.utc).isoformat()
    for sel, odds in [("home", 1.90), ("draw", 3.60), ("away", 4.20)]:
        conn.execute(
            "INSERT INTO odds_snapshots (fixture_id, market_id, market_key, line, "
            "selection_key, provider_selection, bookmaker_id, bookmaker_name, odds, "
            "odds_hash, captured_at_utc, is_closing, source, raw_json) "
            "VALUES (5002, 1, 'match_1x2', NULL, ?, ?, 4, 'Pinnacle', ?, 'h', ?, 0, 'api_football', '{}')",
            (sel, sel, odds, ts),
        )
    # Also insert a betfair_exchange snapshot — must NOT be picked up as reference
    for sel, odds in [("home", 1.85), ("draw", 3.50), ("away", 4.30)]:
        conn.execute(
            "INSERT INTO odds_snapshots (fixture_id, market_id, market_key, line, "
            "selection_key, provider_selection, bookmaker_id, bookmaker_name, odds, "
            "odds_hash, captured_at_utc, is_closing, source, raw_json) "
            "VALUES (5002, 1, 'match_1x2', NULL, ?, ?, 100, 'Betfair Exchange', ?, 'h', ?, 0, 'betfair_exchange', '{}')",
            (sel, sel, odds, ts),
        )
    conn.commit()
    fair, source, _age = scanner_mod.fetch_static_reference(conn, 5002, 1, None)
    assert fair is not None
    assert source == "pinnacle_api_football_static"
    assert "home" in fair and "draw" in fair and "away" in fair


def test_forbidden_methods_refused(conn: sqlite3.Connection) -> None:
    ensure_schema(conn)
    client = _build_fake_client(competitions=[], catalogues=[], books=[])
    cfg = ScannerConfig(mode="CAPTURE_ONLY", duration_sec=0, loop_interval_sec=30)
    ShadowScanner(conn, cfg, client=client)
    # After construction, calling any forbidden method must raise
    for fname in FORBIDDEN_METHODS:
        with pytest.raises(RuntimeError, match="REFUSED"):
            getattr(client.betting, fname)()


def test_normalize_selection_m1() -> None:
    assert (
        ShadowScanner._normalize_selection(
            "MATCH_ODDS", "Bayern", 1, "Bayern", "Dortmund"
        )
        == "home"
    )
    assert (
        ShadowScanner._normalize_selection(
            "MATCH_ODDS", "Dortmund", 1, "Bayern", "Dortmund"
        )
        == "away"
    )
    assert (
        ShadowScanner._normalize_selection(
            "MATCH_ODDS", "The Draw", 1, "Bayern", "Dortmund"
        )
        == "draw"
    )
    assert (
        ShadowScanner._normalize_selection(
            "MATCH_ODDS", "Ghost", 1, "Bayern", "Dortmund"
        )
        is None
    )


def test_normalize_selection_m5() -> None:
    assert (
        ShadowScanner._normalize_selection(
            "OVER_UNDER_25", "Over 2.5 Goals", 5, None, None
        )
        == "over"
    )
    assert (
        ShadowScanner._normalize_selection(
            "OVER_UNDER_25", "Under 2.5 Goals", 5, None, None
        )
        == "under"
    )


def test_segment_key_buckets() -> None:
    assert scanner_mod._segment_key(1, 78, 0.05).endswith("|lt_06")
    assert scanner_mod._segment_key(1, 78, 0.07).endswith("|06_10")
    assert scanner_mod._segment_key(1, 78, 0.15).endswith("|ge_10")
    assert scanner_mod._segment_key(1, 78, None).endswith("|na")


def test_market_suspended_blocks_candidate(conn: sqlite3.Connection) -> None:
    ensure_schema(conn)
    # Seed fixture + reference
    conn.execute(
        "INSERT INTO fixtures_results (fixture_id, league_id, season, kickoff_utc, "
        "home_team, away_team, status) VALUES (5003, 78, 2025, ?, 'Bayern', 'Dortmund', 'NS')",
        (datetime.now(timezone.utc).isoformat(),),
    )
    ts = datetime.now(timezone.utc).isoformat()
    for sel, odds in [("home", 1.90), ("draw", 3.60), ("away", 4.20)]:
        conn.execute(
            "INSERT INTO odds_snapshots (fixture_id, market_id, market_key, line, "
            "selection_key, provider_selection, bookmaker_id, bookmaker_name, odds, "
            "odds_hash, captured_at_utc, is_closing, source, raw_json) "
            "VALUES (5003, 1, 'match_1x2', NULL, ?, ?, 4, 'Pinnacle', ?, 'h', ?, 0, 'api_football', '{}')",
            (sel, sel, odds, ts),
        )
    conn.commit()

    competitions, cats, books = _build_minimal_universe()
    books[0].status = "SUSPENDED"
    home = books[0].runners[0]
    home.ex.available_to_back = [MagicMock(price=2.05, size=200.0)]
    client = _build_fake_client(competitions=competitions, catalogues=cats, books=books)
    cfg = ScannerConfig(mode="SHADOW_WITH_STATIC_REFERENCE", duration_sec=0)
    scanner = ShadowScanner(conn, cfg, client=client)
    run_id = scanner.create_run()
    mapping = {10: 78}
    rm = {int(r.selection_id): {"name": r.runner_name} for r in cats[0].runners}
    scanner._process_runner(run_id, cats[0], books[0], rm, mapping)
    n_cand = conn.execute("SELECT COUNT(*) FROM opportunity_candidates").fetchone()[0]
    assert n_cand == 0
    assert scanner.stats.skipped.get("market_not_open", 0) >= 1


def test_runner_not_active_blocks_candidate(conn: sqlite3.Connection) -> None:
    ensure_schema(conn)
    conn.execute(
        "INSERT INTO fixtures_results (fixture_id, league_id, season, kickoff_utc, "
        "home_team, away_team, status) VALUES (5004, 78, 2025, ?, 'Bayern', 'Dortmund', 'NS')",
        (datetime.now(timezone.utc).isoformat(),),
    )
    ts = datetime.now(timezone.utc).isoformat()
    for sel, odds in [("home", 1.90), ("draw", 3.60), ("away", 4.20)]:
        conn.execute(
            "INSERT INTO odds_snapshots (fixture_id, market_id, market_key, line, "
            "selection_key, provider_selection, bookmaker_id, bookmaker_name, odds, "
            "odds_hash, captured_at_utc, is_closing, source, raw_json) "
            "VALUES (5004, 1, 'match_1x2', NULL, ?, ?, 4, 'Pinnacle', ?, 'h', ?, 0, 'api_football', '{}')",
            (sel, sel, odds, ts),
        )
    conn.commit()
    competitions, cats, books = _build_minimal_universe()
    home = books[0].runners[0]
    home.status = "REMOVED"
    home.ex.available_to_back = [MagicMock(price=2.05, size=200.0)]
    client = _build_fake_client(competitions=competitions, catalogues=cats, books=books)
    cfg = ScannerConfig(mode="SHADOW_WITH_STATIC_REFERENCE", duration_sec=0)
    scanner = ShadowScanner(conn, cfg, client=client)
    run_id = scanner.create_run()
    rm = {int(r.selection_id): {"name": r.runner_name} for r in cats[0].runners}
    scanner._process_runner(run_id, cats[0], books[0], rm, {10: 78})
    n_cand = conn.execute(
        "SELECT COUNT(*) FROM opportunity_candidates WHERE selection_key='home'"
    ).fetchone()[0]
    assert n_cand == 0


def test_super_lig_excluded_at_runtime(conn: sqlite3.Connection) -> None:
    ensure_schema(conn)
    competitions, cats, books = _build_minimal_universe(
        comp_id=99, comp_name="Turkish Super Lig"
    )
    client = _build_fake_client(competitions=competitions, catalogues=cats, books=books)
    cfg = ScannerConfig(mode="CAPTURE_ONLY", duration_sec=0)
    scanner = ShadowScanner(conn, cfg, client=client)
    run_id = scanner.create_run()
    # mapping points 99 → 203 (Süper Lig)
    mapping = {99: 203}
    rm = {int(r.selection_id): {"name": r.runner_name} for r in cats[0].runners}
    scanner._process_runner(run_id, cats[0], books[0], rm, mapping)
    assert scanner.stats.skipped.get("league_excluded", 0) >= 1


def test_unsafe_verdict_when_confirmable_present(conn: sqlite3.Connection) -> None:
    summary = {
        "ticks_captured": 10,
        "unique_markets": 2,
        "unique_events": 2,
        "confirmable_candidates": 1,
    }
    v = scanner_mod._decide_verdict(summary, True, True, True, unsafe=True)
    assert v["verdict"] == "SHADOW_UNSAFE_CONFIRMABLE_CREATED"


def test_verdict_no_markets() -> None:
    s = {
        "ticks_captured": 0,
        "unique_markets": 0,
        "unique_events": 0,
        "confirmable_candidates": 0,
    }
    v = scanner_mod._decide_verdict(s, True, True, False, unsafe=False)
    assert v["verdict"] == "SHADOW_CAPTURE_NO_MARKETS"


def test_verdict_capture_ok() -> None:
    s = {
        "ticks_captured": 100,
        "unique_markets": 5,
        "unique_events": 3,
        "confirmable_candidates": 0,
    }
    v = scanner_mod._decide_verdict(s, True, True, True, unsafe=False)
    assert v["verdict"] == "SHADOW_CAPTURE_OK"


def test_verdict_auth_failed() -> None:
    v = scanner_mod._decide_verdict(
        {
            "confirmable_candidates": 0,
            "unique_markets": 0,
            "ticks_captured": 0,
            "unique_events": 0,
        },
        True,
        False,
        False,
        unsafe=False,
    )
    assert v["verdict"] == "SHADOW_AUTH_FAILED"


def test_verdict_schema_failed() -> None:
    v = scanner_mod._decide_verdict(
        {
            "confirmable_candidates": 0,
            "unique_markets": 0,
            "ticks_captured": 0,
            "unique_events": 0,
        },
        False,
        False,
        False,
        unsafe=False,
    )
    assert v["verdict"] == "SHADOW_SCHEMA_FAILED"


def test_out_dir_outside_audit_artifacts_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="docs/audit_artifacts"):
        scanner_mod._write_smoke_report(
            tmp_path / "nope", 1, {"x": 1}, {"verdict": "X", "reason": "x"}
        )


def test_min_loop_interval_constant_is_30() -> None:
    assert MIN_LOOP_INTERVAL_SEC == 30


def test_protected_existing_tables_listed() -> None:
    # Sanity: documentation of what we never write
    expected = {
        "paper_bets",
        "shadow_bets",
        "bankroll_ledger",
        "prematch_value_signals",
    }
    assert expected.issubset(set(PROTECTED_EXISTING_TABLES))


def test_safety_check_detects_non_opportunity_tables(conn: sqlite3.Connection) -> None:
    before = {
        r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    conn.execute("CREATE TABLE accidental_table (id INTEGER)")
    conn.commit()
    forbidden = scanner_mod._safety_check_tables_written(conn, before)
    assert "accidental_table" in forbidden


def test_app_key_type_is_delayed_constant() -> None:
    assert APP_KEY_TYPE == "delayed"
