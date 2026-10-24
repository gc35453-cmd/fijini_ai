from __future__ import annotations

import sqlite3

from backend.services import pipeline_alerts_service


_CHANNEL_ENV_KEYS = (
    "PIPELINE_ALERT_WEBHOOK_URL",
    "PIPELINE_ALERT_SLACK_WEBHOOK_URL",
    "PIPELINE_ALERT_SMTP_HOST",
    "PIPELINE_ALERT_SMTP_PORT",
    "PIPELINE_ALERT_SMTP_USER",
    "PIPELINE_ALERT_SMTP_PASSWORD",
    "PIPELINE_ALERT_SMTP_FROM",
    "PIPELINE_ALERT_SMTP_TO",
    "PIPELINE_ALERT_SMTP_USE_STARTTLS",
    "PIPELINE_ALERT_FILE_PATH",
)


def _clear_channel_env(monkeypatch) -> None:
    for key in _CHANNEL_ENV_KEYS:
        monkeypatch.delenv(key, raising=False)


def _disable_file_sink(monkeypatch) -> None:
    monkeypatch.setattr(pipeline_alerts_service, "_send_file_alert", lambda payload: False)


def _observability_payload(
    *,
    failed_runs_streak: int,
    matches_for_operating_day: int,
    stale: bool,
) -> dict:
    latest_status = "failed" if failed_runs_streak > 0 else "success"
    return {
        "timestamp_utc": "2026-02-23T12:00:00Z",
        "operating_day_utc": "2026-02-23",
        "latest_run": {
            "id": 101,
            "status": latest_status,
            "finished_at_utc": "2026-02-23T11:58:00Z",
            "error_message": "boom" if latest_status == "failed" else None,
        },
        "stale_fixtures_results": {
            "is_stale": bool(stale),
            "threshold_minutes": 180,
            "last_updated_at_utc": "2026-02-23T06:00:00Z",
        },
        "matches_for_operating_day": int(matches_for_operating_day),
        "no_matches_for_operating_day": int(matches_for_operating_day) == 0,
        "failed_runs_streak": int(failed_runs_streak),
        "failed_last_run": int(failed_runs_streak) > 0,
        "alerts": [],
    }


def test_evaluate_operational_alerts_applies_thresholds() -> None:
    result = pipeline_alerts_service.evaluate_operational_alerts(
        _observability_payload(
            failed_runs_streak=2,
            matches_for_operating_day=0,
            stale=True,
        ),
        thresholds=pipeline_alerts_service.AlertThresholds(
            stale_after_minutes=180,
            failed_runs_streak=2,
            min_matches_for_operating_day=1,
            dedup_window_minutes=60,
        ),
    )
    assert result["should_alert"] is True
    assert result["alerts"] == [
        "failed_runs_streak_threshold",
        "stale_fixtures_results",
        "matches_below_threshold",
    ]


def test_dispatch_operational_alert_records_event(monkeypatch, isolated_database) -> None:
    _clear_channel_env(monkeypatch)
    _disable_file_sink(monkeypatch)
    monkeypatch.setenv("PIPELINE_ALERTS_ENABLED", "true")
    monkeypatch.setenv("PIPELINE_ALERT_WEBHOOK_URL", "https://alerts.example.test/hook")
    monkeypatch.setenv("PIPELINE_ALERT_FAILED_RUNS_STREAK", "1")
    monkeypatch.setenv("PIPELINE_ALERT_MIN_MATCHES_FOR_OPERATING_DAY", "1")
    monkeypatch.setenv("PIPELINE_ALERT_DEDUP_WINDOW_MINUTES", "60")

    sent_payloads = []

    def _fake_post_json(url: str, payload: dict) -> None:
        sent_payloads.append((url, payload))

    monkeypatch.setattr(pipeline_alerts_service, "_post_json", _fake_post_json)

    result = pipeline_alerts_service.dispatch_operational_alert(
        _observability_payload(
            failed_runs_streak=1,
            matches_for_operating_day=0,
            stale=False,
        )
    )

    assert result["enabled"] is True
    assert result["sent"] is True
    assert result["channels"] == ["webhook"]
    assert len(sent_payloads) == 1
    assert sent_payloads[0][0] == "https://alerts.example.test/hook"

    with sqlite3.connect(str(isolated_database)) as conn:
        row = conn.execute("SELECT COUNT(*) FROM pipeline_alert_events").fetchone()
    assert int(row[0]) == 1


def test_dispatch_operational_alert_deduplicates(monkeypatch, isolated_database) -> None:
    _clear_channel_env(monkeypatch)
    _disable_file_sink(monkeypatch)
    monkeypatch.setenv("PIPELINE_ALERTS_ENABLED", "true")
    monkeypatch.setenv("PIPELINE_ALERT_WEBHOOK_URL", "https://alerts.example.test/hook")
    monkeypatch.setenv("PIPELINE_ALERT_FAILED_RUNS_STREAK", "1")
    monkeypatch.setenv("PIPELINE_ALERT_MIN_MATCHES_FOR_OPERATING_DAY", "1")
    monkeypatch.setenv("PIPELINE_ALERT_DEDUP_WINDOW_MINUTES", "120")

    sent_payloads = []

    def _fake_post_json(url: str, payload: dict) -> None:
        sent_payloads.append((url, payload))

    monkeypatch.setattr(pipeline_alerts_service, "_post_json", _fake_post_json)
    observability = _observability_payload(
        failed_runs_streak=1,
        matches_for_operating_day=0,
        stale=False,
    )

    first = pipeline_alerts_service.dispatch_operational_alert(observability)
    second = pipeline_alerts_service.dispatch_operational_alert(observability)

    assert first["sent"] is True
    assert second["sent"] is False
    assert second["reason"] == "dedup_window_active"
    assert len(sent_payloads) == 1


def test_dispatch_operational_alert_records_event_even_without_external_channels(
    monkeypatch, isolated_database, tmp_path
) -> None:
    _clear_channel_env(monkeypatch)
    monkeypatch.setenv("PIPELINE_ALERTS_ENABLED", "true")
    monkeypatch.setenv("PIPELINE_ALERT_FAILED_RUNS_STREAK", "1")
    monkeypatch.setenv("PIPELINE_ALERT_MIN_MATCHES_FOR_OPERATING_DAY", "1")
    alert_file = tmp_path / "alerts.log"
    monkeypatch.setenv("PIPELINE_ALERT_FILE_PATH", str(alert_file))

    result = pipeline_alerts_service.dispatch_operational_alert(
        _observability_payload(
            failed_runs_streak=1,
            matches_for_operating_day=0,
            stale=False,
        )
    )

    assert result["enabled"] is True
    assert result["sent"] is True
    assert result["channels"] == ["file"]
    assert alert_file.exists()
    lines = alert_file.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1

    with sqlite3.connect(str(isolated_database)) as conn:
        row = conn.execute("SELECT COUNT(*) FROM pipeline_alert_events").fetchone()
    assert int(row[0]) == 1


def test_dispatch_operational_alert_records_event_when_all_channels_fail(
    monkeypatch, isolated_database
) -> None:
    _clear_channel_env(monkeypatch)
    _disable_file_sink(monkeypatch)
    monkeypatch.setenv("PIPELINE_ALERTS_ENABLED", "true")
    monkeypatch.setenv("PIPELINE_ALERT_FAILED_RUNS_STREAK", "1")
    monkeypatch.setenv("PIPELINE_ALERT_MIN_MATCHES_FOR_OPERATING_DAY", "1")

    result = pipeline_alerts_service.dispatch_operational_alert(
        _observability_payload(
            failed_runs_streak=1,
            matches_for_operating_day=0,
            stale=False,
        )
    )

    assert result["enabled"] is True
    assert result["sent"] is False
    assert result["reason"] == "no_channels_sent"

    with sqlite3.connect(str(isolated_database)) as conn:
        row = conn.execute("SELECT COUNT(*) FROM pipeline_alert_events").fetchone()
    assert int(row[0]) == 1
