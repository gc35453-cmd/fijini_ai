"""Unit tests for scripts.the_odds_api_feasibility_probe — mocks only."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import the_odds_api_feasibility_probe as probe  # noqa: E402

# ---------------------------------------------------------------------------
# Fake httpx response helpers
# ---------------------------------------------------------------------------


def _resp(status_code: int, body, headers: dict[str, str] | None = None):
    r = MagicMock()
    r.status_code = status_code
    r.json = lambda: body
    r.headers = headers or {}
    return r


SPORTS_BODY = [
    {"key": "soccer_epl", "group": "Soccer", "title": "EPL"},
    {"key": "soccer_spain_la_liga", "group": "Soccer", "title": "La Liga"},
    {"key": "soccer_germany_bundesliga", "group": "Soccer", "title": "Bundesliga"},
    {"key": "soccer_italy_serie_a", "group": "Soccer", "title": "Serie A"},
    {"key": "soccer_france_ligue_one", "group": "Soccer", "title": "Ligue 1"},
    {"key": "soccer_netherlands_eredivisie", "group": "Soccer", "title": "Eredivisie"},
    {"key": "soccer_portugal_primeira_liga", "group": "Soccer", "title": "Primeira"},
    {"key": "soccer_brazil_campeonato", "group": "Soccer", "title": "Brasileirao"},
    {"key": "soccer_turkey_super_lig", "group": "Soccer", "title": "Super Lig"},
    {"key": "basketball_nba", "group": "Basketball", "title": "NBA"},
]


def _odds_event(*, bookmakers):
    return {
        "id": "evt1",
        "sport_key": "soccer_epl",
        "commence_time": "2026-05-17T15:00:00Z",
        "home_team": "A",
        "away_team": "B",
        "bookmakers": bookmakers,
    }


def _bm(key, *, h2h=True, totals_25=True, last_update="2026-05-15T05:00:00Z"):
    markets = []
    if h2h:
        markets.append(
            {
                "key": "h2h",
                "last_update": last_update,
                "outcomes": [
                    {"name": "A", "price": 2.0},
                    {"name": "B", "price": 3.6},
                    {"name": "Draw", "price": 3.5},
                ],
            }
        )
    if totals_25:
        markets.append(
            {
                "key": "totals",
                "last_update": last_update,
                "outcomes": [
                    {"name": "Over", "price": 2.0, "point": 2.5},
                    {"name": "Under", "price": 1.9, "point": 2.5},
                ],
            }
        )
    return {"key": key, "title": key, "last_update": last_update, "markets": markets}


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_detects_env_var_variants(monkeypatch: pytest.MonkeyPatch) -> None:
    for v in probe.ENV_VAR_CANDIDATES:
        monkeypatch.delenv(v, raising=False)
    assert probe._detect_api_key() == (None, None)

    monkeypatch.setenv("THEODDS_API_KEY", "abcd1234abcd1234")
    k, name = probe._detect_api_key()
    assert name == "THEODDS_API_KEY"
    assert k == "abcd1234abcd1234"

    monkeypatch.setenv("ODDS_API_KEY", "different_key_value123")
    monkeypatch.delenv("THE_ODDS_API_KEY", raising=False)
    monkeypatch.delenv("THEODDS_API_KEY", raising=False)
    k, name = probe._detect_api_key()
    assert name == "ODDS_API_KEY"

    monkeypatch.setenv("THE_ODDS_API_KEY", "primary_key_value123")
    k, name = probe._detect_api_key()
    # THE_ODDS_API_KEY is first in candidates list → wins
    assert name == "THE_ODDS_API_KEY"


def test_key_length_bucket() -> None:
    assert probe._key_length_bucket(None) == "missing"
    assert probe._key_length_bucket("") == "missing"
    assert probe._key_length_bucket("short") == "short"
    assert probe._key_length_bucket("a" * 32) == "present"


def test_missing_key_yields_not_configured(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    for v in probe.ENV_VAR_CANDIDATES:
        monkeypatch.delenv(v, raising=False)
    monkeypatch.chdir(ROOT)
    out_dir = ROOT / "docs/audit_artifacts"
    result = probe.run(out_dir, ["soccer_epl"], "h2h,totals", "eu", None)
    jpath = Path(result["json"])
    mpath = Path(result["md"])
    try:
        payload = json.loads(jpath.read_text())
        assert payload["decision"]["verdict"] == "THE_ODDS_API_NOT_CONFIGURED"
        assert payload["configuration"]["has_api_key"] is False
    finally:
        jpath.unlink(missing_ok=True)
        mpath.unlink(missing_ok=True)


def test_auth_failed_when_sports_401(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("THE_ODDS_API_KEY", "bad_key_value_xyz_1234")

    class FakeClient:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def get(self, url, params=None):
            return _resp(
                401, {"message": "Invalid API key"}, {"x-requests-remaining": "500"}
            )

    monkeypatch.setattr(
        "scripts.the_odds_api_feasibility_probe.httpx.Client", FakeClient
    )
    monkeypatch.chdir(ROOT)
    out_dir = ROOT / "docs/audit_artifacts"
    result = probe.run(out_dir, ["soccer_epl"], "h2h,totals", "eu", None)
    jpath = Path(result["json"])
    mpath = Path(result["md"])
    try:
        payload = json.loads(jpath.read_text())
        assert payload["decision"]["verdict"] == "THE_ODDS_API_AUTH_FAILED"
        # Key must never appear in output
        assert "bad_key_value_xyz_1234" not in jpath.read_text()
        assert "bad_key_value_xyz_1234" not in mpath.read_text()
    finally:
        jpath.unlink(missing_ok=True)
        mpath.unlink(missing_ok=True)


def test_parses_soccer_sports() -> None:
    a = probe.analyze_sports(SPORTS_BODY)
    assert a["sports_total"] == 10
    assert a["soccer_sports"] == 9
    assert a["has_epl"] is True
    assert a["has_super_lig"] is True
    assert a["has_la_liga"] is True
    assert "soccer_epl" in a["expected_found"]
    assert a["expected_missing"] == []


def test_detects_h2h_and_totals_2_5() -> None:
    events = [
        _odds_event(bookmakers=[_bm("pinnacle"), _bm("betfair_ex_eu"), _bm("bet365")])
    ]
    a = probe.analyze_odds_payload("soccer_epl", events)
    assert a["has_h2h"] is True
    assert a["has_totals"] is True
    assert a["has_totals_2_5"] is True
    assert "h2h" in a["markets_detected"]
    assert "totals" in a["markets_detected"]
    assert a["bookmaker_last_update_rows"] >= 3


def test_detects_useful_bookmakers() -> None:
    events = [
        _odds_event(
            bookmakers=[
                _bm("pinnacle"),
                _bm("betfair_ex_uk"),
                _bm("bet365"),
                _bm("foo"),
            ]
        )
    ]
    a = probe.analyze_odds_payload("soccer_epl", events)
    assert "pinnacle" in a["useful_bookmakers_detected"]
    assert "betfair_ex_uk" in a["useful_bookmakers_detected"]
    assert "bet365" in a["useful_bookmakers_detected"]
    assert "foo" not in a["useful_bookmakers_detected"]
    assert a["useful_bookmakers_count"] == 3


def test_coverage_flags_full() -> None:
    a = probe.analyze_odds_payload(
        "soccer_epl",
        [
            _odds_event(
                bookmakers=[_bm("pinnacle"), _bm("betfair_ex_eu"), _bm("bet365")]
            )
        ],
    )
    cov = probe._coverage_flags([a])
    assert cov["supports_m1_h2h"] is True
    assert cov["supports_m5_totals_2_5"] is True
    assert cov["supports_pinnacle"] is True
    assert cov["supports_betfair_exchange"] is True
    assert cov["supports_bet365"] is True
    assert cov["can_build_reference_fair"] is True
    assert cov["can_compare_to_betfair_direct"] is True
    assert cov["has_tick_history"] is False
    assert cov["timestamp_quality"] == "per_bookmaker_update"


def test_timestamp_quality_missing() -> None:
    a = probe.analyze_odds_payload(
        "soccer_epl",
        [_odds_event(bookmakers=[_bm("pinnacle", last_update=None)])],
    )
    cov = probe._coverage_flags([a])
    # last_update=None falls through (probe only counts truthy)
    assert cov["timestamp_quality"] in {"missing", "partial_per_bookmaker_update"}


def test_credit_usage_extracted_from_headers() -> None:
    h = {
        "x-requests-remaining": "498",
        "x-requests-used": "2",
        "x-requests-last": "1",
    }
    q = probe._extract_quota_headers(h)
    assert q["x_requests_remaining"] == 498
    assert q["x_requests_used"] == 2
    assert q["x_requests_last"] == 1


def test_credit_cost_estimates() -> None:
    est = probe.estimate_credit_costs(n_sports=2, n_regions=1, n_markets=2)
    assert est["credits_per_full_scan"] == 4
    assert est["credits_per_60min_loop_per_day"] == 4 * 24
    assert est["credits_per_60min_loop_per_month"] == 4 * 24 * 30
    assert est["free_tier_monthly_budget"] == 500


def test_verdict_go(monkeypatch: pytest.MonkeyPatch) -> None:
    cov = {
        "useful_bookmakers_n": 3,
        "supports_m1_h2h": True,
        "supports_m5_totals_2_5": True,
        "supports_pinnacle": True,
        "supports_betfair_exchange": True,
        "supports_bet365": True,
        "timestamp_quality": "per_bookmaker_update",
    }
    dec = probe.decide("k", {"ok": True, "status_code": 200}, cov, [{"ok": True}])
    assert dec["verdict"] == "THE_ODDS_API_FEASIBILITY_GO"


def test_verdict_limited_when_no_pinnacle() -> None:
    cov = {
        "useful_bookmakers_n": 3,
        "supports_m1_h2h": True,
        "supports_m5_totals_2_5": True,
        "supports_pinnacle": False,
        "supports_betfair_exchange": True,
        "supports_bet365": True,
        "timestamp_quality": "per_bookmaker_update",
    }
    dec = probe.decide("k", {"ok": True}, cov, [{"ok": True}])
    assert dec["verdict"] == "THE_ODDS_API_LIMITED_MVP"


def test_verdict_not_enough_no_markets() -> None:
    cov = {
        "useful_bookmakers_n": 5,
        "supports_m1_h2h": False,
        "supports_m5_totals_2_5": True,
        "supports_pinnacle": True,
        "supports_betfair_exchange": True,
        "supports_bet365": True,
        "timestamp_quality": "per_bookmaker_update",
    }
    dec = probe.decide("k", {"ok": True}, cov, [{"ok": True}])
    assert dec["verdict"] == "THE_ODDS_API_NOT_ENOUGH"


def test_verdict_not_enough_few_bookmakers() -> None:
    cov = {
        "useful_bookmakers_n": 1,
        "supports_m1_h2h": True,
        "supports_m5_totals_2_5": True,
        "supports_pinnacle": True,
        "supports_betfair_exchange": False,
        "supports_bet365": False,
        "timestamp_quality": "per_bookmaker_update",
    }
    dec = probe.decide("k", {"ok": True}, cov, [{"ok": True}])
    assert dec["verdict"] == "THE_ODDS_API_NOT_ENOUGH"


def test_verdict_not_configured_when_no_key() -> None:
    dec = probe.decide(None, {"ok": False}, None, [])
    assert dec["verdict"] == "THE_ODDS_API_NOT_CONFIGURED"


def test_out_dir_outside_audit_artifacts_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="docs/audit_artifacts"):
        probe.run(tmp_path / "nope", ["soccer_epl"], "h2h,totals", "eu", None)


def test_full_run_with_mocked_api(monkeypatch: pytest.MonkeyPatch) -> None:
    """End-to-end with all calls mocked → THE_ODDS_API_FEASIBILITY_GO."""
    monkeypatch.setenv("THE_ODDS_API_KEY", "MOCK_KEY_ABCDEF1234567890")

    used = {"counter": 0}

    class FakeClient:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def get(self, url, params=None):
            used["counter"] += 1
            if url.endswith("/sports"):
                return _resp(
                    200,
                    SPORTS_BODY,
                    {"x-requests-remaining": "500", "x-requests-used": "0"},
                )
            # odds endpoint
            return _resp(
                200,
                [
                    _odds_event(
                        bookmakers=[
                            _bm("pinnacle"),
                            _bm("betfair_ex_eu"),
                            _bm("bet365"),
                        ]
                    )
                ],
                {
                    "x-requests-remaining": str(500 - used["counter"] * 2),
                    "x-requests-used": str(used["counter"] * 2),
                    "x-requests-last": "2",
                },
            )

    monkeypatch.setattr(
        "scripts.the_odds_api_feasibility_probe.httpx.Client", FakeClient
    )
    monkeypatch.chdir(ROOT)
    out_dir = ROOT / "docs/audit_artifacts"
    result = probe.run(
        out_dir,
        ["soccer_epl", "soccer_spain_la_liga"],
        "h2h,totals",
        "eu",
        None,
    )
    jpath = Path(result["json"])
    mpath = Path(result["md"])
    try:
        payload = json.loads(jpath.read_text())
        assert payload["decision"]["verdict"] == "THE_ODDS_API_FEASIBILITY_GO"
        assert payload["configuration"]["has_api_key"] is True
        assert payload["coverage"]["supports_pinnacle"] is True
        assert payload["coverage"]["supports_betfair_exchange"] is True
        # Key never appears in output
        body = jpath.read_text() + mpath.read_text()
        assert "MOCK_KEY_ABCDEF1234567890" not in body
        # Credit accounting
        cu = payload["credit_usage"]
        assert cu["credits_used_this_probe"] is not None
    finally:
        jpath.unlink(missing_ok=True)
        mpath.unlink(missing_ok=True)


def test_full_run_does_not_print_api_key(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    monkeypatch.setenv("THE_ODDS_API_KEY", "SECRET_OBVIOUS_KEY_98765")

    class FakeClient:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def get(self, url, params=None):
            return _resp(200, [] if url.endswith("/sports") else [], {})

    monkeypatch.setattr(
        "scripts.the_odds_api_feasibility_probe.httpx.Client", FakeClient
    )
    monkeypatch.chdir(ROOT)
    out_dir = ROOT / "docs/audit_artifacts"
    result = probe.run(out_dir, ["soccer_epl"], "h2h,totals", "eu", None)
    captured = capsys.readouterr()
    jpath = Path(result["json"])
    mpath = Path(result["md"])
    try:
        all_text = captured.out + captured.err + jpath.read_text() + mpath.read_text()
        assert "SECRET_OBVIOUS_KEY_98765" not in all_text
    finally:
        jpath.unlink(missing_ok=True)
        mpath.unlink(missing_ok=True)
