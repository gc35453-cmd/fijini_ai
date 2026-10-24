"""Unit tests for scripts.betfair_direct_api_probe — uses mocks, no real network."""

from __future__ import annotations

import json
import os
import sys
import types
from pathlib import Path
from unittest.mock import MagicMock

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


# ---------------------------------------------------------------------------
# Install a fake `betfairlightweight` module before importing the probe so it
# never tries to talk to a real Betfair server.
# ---------------------------------------------------------------------------


def _install_fake_betfairlightweight() -> tuple[MagicMock, MagicMock]:
    api_client_factory = MagicMock(name="APIClient")
    fake_pkg = types.ModuleType("betfairlightweight")
    fake_pkg.APIClient = api_client_factory  # type: ignore[attr-defined]

    filters_mod = types.ModuleType("betfairlightweight.filters")

    def market_filter(**kwargs):
        return {"_filter": kwargs}

    def price_projection(price_data=None):
        return {"price_data": list(price_data or [])}

    filters_mod.market_filter = market_filter  # type: ignore[attr-defined]
    filters_mod.price_projection = price_projection  # type: ignore[attr-defined]
    fake_pkg.filters = filters_mod  # type: ignore[attr-defined]

    sys.modules["betfairlightweight"] = fake_pkg
    sys.modules["betfairlightweight.filters"] = filters_mod
    return fake_pkg, api_client_factory


_install_fake_betfairlightweight()

from scripts import betfair_direct_api_probe as probe  # noqa: E402

# ---------------------------------------------------------------------------
# Helpers to build fake Betfair objects
# ---------------------------------------------------------------------------


def _make_runner(
    *,
    back_price=2.0,
    back_size=120.0,
    lay_price=2.02,
    lay_size=80.0,
    ltp=2.01,
    total_matched=500.0,
    status="ACTIVE",
):
    runner = MagicMock()
    runner.status = status
    runner.selection_id = 12345
    ex = MagicMock()
    ex.available_to_back = (
        [MagicMock(price=back_price, size=back_size)] if back_price else []
    )
    ex.available_to_lay = (
        [MagicMock(price=lay_price, size=lay_size)] if lay_price else []
    )
    runner.ex = ex
    runner.last_price_traded = ltp
    runner.total_matched = total_matched
    return runner


def _make_book(market_id="1.123", runners=None, total_matched=1000.0):
    book = MagicMock()
    book.market_id = market_id
    book.runners = runners or []
    book.total_matched = total_matched
    return book


def _make_competition(comp_id, name):
    comp = MagicMock()
    comp.competition.id = comp_id
    comp.competition.name = name
    return comp


def _make_catalogue(
    market_id="1.123",
    market_type="MATCH_ODDS",
    event_id=999,
    comp_id=10,
    comp_name="German Bundesliga",
):
    cat = MagicMock()
    cat.market_id = market_id
    cat.description = MagicMock(market_type=market_type)
    cat.event = MagicMock()
    cat.event.id = event_id
    cat.event.name = "Team A v Team B"
    cat.competition = MagicMock()
    cat.competition.id = comp_id
    cat.competition.name = comp_name
    import datetime as _dt

    cat.market_start_time = _dt.datetime(2026, 5, 16, 18, 0, tzinfo=_dt.timezone.utc)
    cat.runners = []
    return cat


def _make_client(*, login_raises=None, competitions=None, catalogues=None, books=None):
    client = MagicMock()
    if login_raises is not None:
        client.login.side_effect = login_raises
        client.login_interactive.side_effect = login_raises
    client.betting.list_competitions.return_value = competitions or []
    client.betting.list_market_catalogue.return_value = catalogues or []
    client.betting.list_market_book.return_value = books or []
    return client


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_no_secrets_printed(
    capsys: pytest.CaptureFixture, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("BETFAIR_APP_KEY", "SECRET_APP_KEY_XYZ")
    monkeypatch.setenv("BETFAIR_USERNAME", "secret_user@example.com")
    monkeypatch.setenv("BETFAIR_PASSWORD", "S3cr3tP@ss")
    monkeypatch.setenv("BETFAIR_CERT_PATH", "")
    monkeypatch.setenv("BETFAIR_KEY_PATH", "")

    fake_client = _make_client(
        login_raises=RuntimeError("auth fail SECRET_APP_KEY_XYZ")
    )
    monkeypatch.setattr(
        "scripts.betfair_direct_api_probe.attempt_login",
        lambda secrets: (
            None,
            {
                "login_ok": False,
                "auth_mode": "interactive",
                "error_class": "RuntimeError",
                "sanitized_error": probe._sanitize(
                    "auth fail SECRET_APP_KEY_XYZ", secrets
                ),
                "latency_ms": 12.0,
            },
        ),
    )

    monkeypatch.chdir(ROOT)
    out_dir = ROOT / "docs/audit_artifacts"
    result = probe.run(out_dir, hours_ahead=1)
    jpath = Path(result["json"])
    mpath = Path(result["md"])
    try:
        body = (
            jpath.read_text()
            + "\n"
            + mpath.read_text()
            + "\n"
            + capsys.readouterr().out
        )
        assert "SECRET_APP_KEY_XYZ" not in body
        assert "S3cr3tP@ss" not in body
        assert "secret_user@example.com" not in body
    finally:
        jpath.unlink(missing_ok=True)
        mpath.unlink(missing_ok=True)


def test_detects_missing_env_vars(monkeypatch: pytest.MonkeyPatch) -> None:
    for v in (
        "BETFAIR_APP_KEY",
        "BETFAIR_USERNAME",
        "BETFAIR_PASSWORD",
        "BETFAIR_CERT_PATH",
        "BETFAIR_KEY_PATH",
    ):
        monkeypatch.delenv(v, raising=False)
    cfg = probe.check_configuration()
    assert cfg["has_app_key"] is False
    assert cfg["has_username"] is False
    assert cfg["has_password"] is False
    assert cfg["has_cert_path"] is False
    assert cfg["has_key_path"] is False
    assert cfg["cert_file_exists"] is False
    assert cfg["key_file_exists"] is False
    dec = probe.decide(cfg, {"login_ok": False}, None)
    assert dec["verdict"] == "BETFAIR_DIRECT_NOT_CONFIGURED"


def test_detects_missing_cert_files(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("BETFAIR_APP_KEY", "x")
    monkeypatch.setenv("BETFAIR_USERNAME", "x")
    monkeypatch.setenv("BETFAIR_PASSWORD", "x")
    monkeypatch.setenv("BETFAIR_CERT_PATH", str(tmp_path / "nope.crt"))
    monkeypatch.setenv("BETFAIR_KEY_PATH", str(tmp_path / "nope.key"))
    cfg = probe.check_configuration()
    assert cfg["has_cert_path"] is True
    assert cfg["has_key_path"] is True
    assert cfg["cert_file_exists"] is False
    assert cfg["key_file_exists"] is False
    assert cfg["cert_file_basename"] == "nope.crt"
    assert cfg["key_file_basename"] == "nope.key"


def test_login_failure_produces_auth_failed_verdict(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("BETFAIR_APP_KEY", "k")
    monkeypatch.setenv("BETFAIR_USERNAME", "u")
    monkeypatch.setenv("BETFAIR_PASSWORD", "p")
    monkeypatch.setenv("BETFAIR_CERT_PATH", "")
    monkeypatch.setenv("BETFAIR_KEY_PATH", "")

    fake_pkg = sys.modules["betfairlightweight"]
    fake_client = _make_client(login_raises=RuntimeError("BAD"))
    fake_pkg.APIClient.return_value = fake_client  # type: ignore[attr-defined]

    monkeypatch.chdir(ROOT)
    out_dir = ROOT / "docs/audit_artifacts"
    result = probe.run(out_dir, hours_ahead=1)
    jpath = Path(result["json"])
    mpath = Path(result["md"])
    try:
        payload = json.loads(jpath.read_text())
        assert payload["decision"]["verdict"] == "BETFAIR_DIRECT_AUTH_FAILED"
        assert payload["login"]["login_ok"] is False
        # No betting write methods called
        for fname in probe.FORBIDDEN_METHODS:
            assert not getattr(fake_client.betting, fname).called, fname
    finally:
        jpath.unlink(missing_ok=True)
        mpath.unlink(missing_ok=True)


def test_login_success_with_market_data_produces_ready_verdict(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("BETFAIR_APP_KEY", "k")
    monkeypatch.setenv("BETFAIR_USERNAME", "u")
    monkeypatch.setenv("BETFAIR_PASSWORD", "p")
    monkeypatch.setenv("BETFAIR_CERT_PATH", "")
    monkeypatch.setenv("BETFAIR_KEY_PATH", "")

    fake_pkg = sys.modules["betfairlightweight"]
    runners = [
        _make_runner(back_price=2.0, back_size=200.0, lay_price=2.02, lay_size=150.0),
        _make_runner(back_price=4.0, back_size=80.0, lay_price=4.2, lay_size=120.0),
        _make_runner(back_price=3.5, back_size=300.0, lay_price=3.6, lay_size=250.0),
    ]
    fake_client = _make_client(
        competitions=[
            _make_competition(10, "German Bundesliga"),
            _make_competition(20, "Estonian Premier League"),  # ignored
        ],
        catalogues=[_make_catalogue() for _ in range(3)],
        books=[_make_book(runners=runners) for _ in range(3)],
    )
    fake_pkg.APIClient.return_value = fake_client  # type: ignore[attr-defined]

    monkeypatch.chdir(ROOT)
    out_dir = ROOT / "docs/audit_artifacts"
    result = probe.run(out_dir, hours_ahead=48)
    jpath = Path(result["json"])
    mpath = Path(result["md"])
    try:
        payload = json.loads(jpath.read_text())
        assert payload["decision"]["verdict"] == "BETFAIR_DIRECT_READY_FOR_SHADOW"
        assert payload["login"]["login_ok"] is True
        assert payload["competitions"]["competitions_mapped_to_internal_leagues"] == 1
        book = payload["market_book"]
        assert book["runners_with_back_price"] > 0
        assert book["runners_with_back_size"] > 0
        assert book["runners_with_lay_price"] > 0
        assert book["runners_with_lay_size"] > 0
        assert book["liquid_markets_n"] > 0
        # No betting writes
        for fname in probe.FORBIDDEN_METHODS:
            assert not getattr(fake_client.betting, fname).called, fname
    finally:
        jpath.unlink(missing_ok=True)
        mpath.unlink(missing_ok=True)


def test_login_success_but_no_data_is_data_insufficient(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("BETFAIR_APP_KEY", "k")
    monkeypatch.setenv("BETFAIR_USERNAME", "u")
    monkeypatch.setenv("BETFAIR_PASSWORD", "p")
    monkeypatch.setenv("BETFAIR_CERT_PATH", "")
    monkeypatch.setenv("BETFAIR_KEY_PATH", "")

    fake_pkg = sys.modules["betfairlightweight"]
    fake_client = _make_client(
        competitions=[_make_competition(10, "German Bundesliga")],
        catalogues=[],
        books=[],
    )
    fake_pkg.APIClient.return_value = fake_client  # type: ignore[attr-defined]

    monkeypatch.chdir(ROOT)
    out_dir = ROOT / "docs/audit_artifacts"
    result = probe.run(out_dir, hours_ahead=48)
    jpath = Path(result["json"])
    mpath = Path(result["md"])
    try:
        payload = json.loads(jpath.read_text())
        assert (
            payload["decision"]["verdict"] == "BETFAIR_DIRECT_AUTH_OK_DATA_INSUFFICIENT"
        )
    finally:
        jpath.unlink(missing_ok=True)
        mpath.unlink(missing_ok=True)


def test_ready_verdict_requires_sizes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BETFAIR_APP_KEY", "k")
    monkeypatch.setenv("BETFAIR_USERNAME", "u")
    monkeypatch.setenv("BETFAIR_PASSWORD", "p")
    monkeypatch.setenv("BETFAIR_CERT_PATH", "")
    monkeypatch.setenv("BETFAIR_KEY_PATH", "")

    fake_pkg = sys.modules["betfairlightweight"]
    # All sizes zero → not ready
    runners = [
        _make_runner(back_price=2.0, back_size=0.0, lay_price=2.02, lay_size=0.0)
    ]
    fake_client = _make_client(
        competitions=[_make_competition(10, "German Bundesliga")],
        catalogues=[_make_catalogue()],
        books=[_make_book(runners=runners)],
    )
    fake_pkg.APIClient.return_value = fake_client  # type: ignore[attr-defined]

    monkeypatch.chdir(ROOT)
    out_dir = ROOT / "docs/audit_artifacts"
    result = probe.run(out_dir, hours_ahead=48)
    jpath = Path(result["json"])
    mpath = Path(result["md"])
    try:
        payload = json.loads(jpath.read_text())
        assert (
            payload["decision"]["verdict"] == "BETFAIR_DIRECT_AUTH_OK_DATA_INSUFFICIENT"
        )
    finally:
        jpath.unlink(missing_ok=True)
        mpath.unlink(missing_ok=True)


def test_out_dir_outside_audit_artifacts_rejected(tmp_path: Path) -> None:
    bad = tmp_path / "not_audit"
    with pytest.raises(ValueError, match="docs/audit_artifacts"):
        probe.run(bad, hours_ahead=1)


def test_price_projection_uses_back_lay_and_sizes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify the probe asks Betfair for back/lay prices and sizes (EX_BEST_OFFERS)."""
    monkeypatch.setenv("BETFAIR_APP_KEY", "k")
    monkeypatch.setenv("BETFAIR_USERNAME", "u")
    monkeypatch.setenv("BETFAIR_PASSWORD", "p")

    fake_pkg = sys.modules["betfairlightweight"]
    runners = [_make_runner()]
    catalogues = [_make_catalogue()]
    fake_client = _make_client(
        competitions=[_make_competition(10, "German Bundesliga")],
        catalogues=catalogues,
        books=[_make_book(runners=runners)],
    )
    fake_pkg.APIClient.return_value = fake_client  # type: ignore[attr-defined]

    monkeypatch.chdir(ROOT)
    out_dir = ROOT / "docs/audit_artifacts"
    result = probe.run(out_dir, hours_ahead=48)
    try:
        # list_market_book was called with a price_projection including EX_BEST_OFFERS
        call_kwargs = fake_client.betting.list_market_book.call_args.kwargs
        pp = call_kwargs["price_projection"]
        assert "EX_BEST_OFFERS" in pp["price_data"]
    finally:
        Path(result["json"]).unlink(missing_ok=True)
        Path(result["md"]).unlink(missing_ok=True)


def test_liquidity_summary_min_median_max(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BETFAIR_APP_KEY", "k")
    monkeypatch.setenv("BETFAIR_USERNAME", "u")
    monkeypatch.setenv("BETFAIR_PASSWORD", "p")

    fake_pkg = sys.modules["betfairlightweight"]
    runners = [
        _make_runner(back_size=50.0, lay_size=200.0),
        _make_runner(back_size=150.0, lay_size=100.0),
        _make_runner(back_size=300.0, lay_size=400.0),
    ]
    fake_client = _make_client(
        competitions=[_make_competition(10, "German Bundesliga")],
        catalogues=[_make_catalogue()],
        books=[_make_book(runners=runners)],
    )
    fake_pkg.APIClient.return_value = fake_client  # type: ignore[attr-defined]

    monkeypatch.chdir(ROOT)
    out_dir = ROOT / "docs/audit_artifacts"
    result = probe.run(out_dir, hours_ahead=48)
    jpath = Path(result["json"])
    try:
        payload = json.loads(jpath.read_text())
        bs = payload["market_book"]["back_size_stats"]
        ls = payload["market_book"]["lay_size_stats"]
        assert bs["min"] == 50.0
        assert bs["max"] == 300.0
        assert bs["median"] == 150.0
        assert ls["min"] == 100.0
        assert ls["max"] == 400.0
        assert ls["median"] == 200.0
    finally:
        jpath.unlink(missing_ok=True)
        Path(result["md"]).unlink(missing_ok=True)


def test_forbidden_methods_never_called(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BETFAIR_APP_KEY", "k")
    monkeypatch.setenv("BETFAIR_USERNAME", "u")
    monkeypatch.setenv("BETFAIR_PASSWORD", "p")

    fake_pkg = sys.modules["betfairlightweight"]
    fake_client = _make_client(
        competitions=[_make_competition(10, "German Bundesliga")],
        catalogues=[_make_catalogue()],
        books=[_make_book(runners=[_make_runner()])],
    )
    fake_pkg.APIClient.return_value = fake_client  # type: ignore[attr-defined]

    monkeypatch.chdir(ROOT)
    out_dir = ROOT / "docs/audit_artifacts"
    result = probe.run(out_dir, hours_ahead=48)
    try:
        for fname in probe.FORBIDDEN_METHODS:
            assert not getattr(
                fake_client.betting, fname
            ).called, f"forbidden method {fname} should never be invoked"
    finally:
        Path(result["json"]).unlink(missing_ok=True)
        Path(result["md"]).unlink(missing_ok=True)


def test_sanitize_redacts_secrets() -> None:
    text = "Login failed: bad app_key=APPK_XYZ for user=joe@x.com pw=hunter2"
    secrets = ["APPK_XYZ", "joe@x.com", "hunter2"]
    out = probe._sanitize(text, secrets)
    assert "APPK_XYZ" not in out
    assert "joe@x.com" not in out
    assert "hunter2" not in out
    assert "REDACTED" in out


def test_decide_rules_table() -> None:
    cfg_ok = {
        "has_app_key": True,
        "has_username": True,
        "has_password": True,
        "has_cert_path": False,
        "has_key_path": False,
        "cert_file_exists": False,
        "key_file_exists": False,
    }
    cfg_missing = {**cfg_ok, "has_app_key": False}
    assert (
        probe.decide(cfg_missing, {"login_ok": True}, None)["verdict"]
        == "BETFAIR_DIRECT_NOT_CONFIGURED"
    )
    assert (
        probe.decide(
            cfg_ok,
            {"login_ok": False, "error_class": "x", "sanitized_error": "y"},
            None,
        )["verdict"]
        == "BETFAIR_DIRECT_AUTH_FAILED"
    )
    assert (
        probe.decide(cfg_ok, {"login_ok": True}, None)["verdict"]
        == "BETFAIR_DIRECT_AUTH_OK_DATA_INSUFFICIENT"
    )
    book_good = {
        "sampled_markets_n": 3,
        "runners_with_back_price": 9,
        "runners_with_back_size": 9,
        "runners_with_lay_price": 9,
        "runners_with_lay_size": 9,
        "liquid_markets_n": 3,
        "liquidity_threshold": 100.0,
    }
    assert (
        probe.decide(cfg_ok, {"login_ok": True}, book_good)["verdict"]
        == "BETFAIR_DIRECT_READY_FOR_SHADOW"
    )
    book_no_liquid = {**book_good, "liquid_markets_n": 0}
    assert (
        probe.decide(cfg_ok, {"login_ok": True}, book_no_liquid)["verdict"]
        == "BETFAIR_DIRECT_AUTH_OK_DATA_INSUFFICIENT"
    )


def test_app_key_type_unknown() -> None:
    info = probe.detect_app_key_type()
    assert info["app_key_type"] == "unknown"
    assert info["delayed_or_live_requires_manual_confirmation"] is True
