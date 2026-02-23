from __future__ import annotations

from datetime import datetime, timezone

import pytest

from backend.services import pipeline_runs_service


@pytest.fixture(autouse=True)
def _reset_pipeline_runtime():
    pipeline_runs_service.stop_pipeline_scheduler()
    yield
    pipeline_runs_service.stop_pipeline_scheduler()
    pipeline_runs_service.wait_until_idle(timeout_seconds=5.0)


def test_process_claimed_run_dispatches_operational_alert(monkeypatch, isolated_database) -> None:
    del isolated_database  # fixture applies DB isolation env/patching
    monkeypatch.setenv("PIPELINE_ALERTS_ENABLED", "true")
    monkeypatch.setattr(pipeline_runs_service, "_start_worker_if_needed", lambda: None)

    dispatched = {}

    def _fake_dispatch(observability: dict) -> dict:
        dispatched["observability"] = observability
        return {
            "enabled": True,
            "sent": False,
            "reason": "test",
            "alerts": [],
        }

    monkeypatch.setattr(
        pipeline_runs_service.pipeline_alerts_service,
        "dispatch_operational_alert",
        _fake_dispatch,
    )

    monkeypatch.setattr(
        pipeline_runs_service,
        "_step_ingest_fixtures_results",
        lambda operating_day_utc, dry_run: ("success", {"operating_day_utc": operating_day_utc, "dry_run": dry_run}),
    )
    monkeypatch.setattr(
        pipeline_runs_service,
        "_step_sync_partidos",
        lambda: ("success", {"synced": 0}),
    )
    monkeypatch.setattr(
        pipeline_runs_service,
        "_step_sync_odds",
        lambda operating_day_utc, dry_run: ("success", {"operating_day_utc": operating_day_utc, "dry_run": dry_run}),
    )
    monkeypatch.setattr(
        pipeline_runs_service,
        "_step_compute_signals",
        lambda operating_day_utc, dry_run: ("success", {"snapshot_date": operating_day_utc, "dry_run": dry_run}),
    )
    monkeypatch.setattr(
        pipeline_runs_service,
        "_step_pick_paper_bets",
        lambda operating_day_utc, dry_run: ("success", {"snapshot_date": operating_day_utc, "dry_run": dry_run}),
    )
    monkeypatch.setattr(
        pipeline_runs_service,
        "_step_sync_results_dry_run",
        lambda: ("success", {"dry_run": True}),
    )
    monkeypatch.setattr(
        pipeline_runs_service,
        "_step_sync_results_commit",
        lambda dry_run: ("success", {"dry_run": dry_run}),
    )
    monkeypatch.setattr(
        pipeline_runs_service,
        "_step_settle_paper_bets",
        lambda dry_run: ("success", {"dry_run": dry_run}),
    )

    operating_day_utc = datetime.now(timezone.utc).date().isoformat()
    run = pipeline_runs_service.enqueue_pipeline_run(
        operating_day_utc=operating_day_utc,
        dry_run=True,
        requested_by="unit@test",
        trigger_source=pipeline_runs_service.RUN_SOURCE_MANUAL,
        force=True,
    )
    claimed = pipeline_runs_service._claim_next_pending_run()  # type: ignore[attr-defined]
    assert claimed is not None
    assert int(claimed["id"]) == int(run["id"])

    pipeline_runs_service._process_claimed_run(claimed)  # type: ignore[attr-defined]

    completed = pipeline_runs_service.get_pipeline_run(int(run["id"]))
    assert completed is not None
    assert completed["status"] == "success"

    observability = dispatched.get("observability")
    assert isinstance(observability, dict)
    assert observability["latest_run"]["id"] == int(run["id"])
    assert isinstance(observability["failed_runs_streak"], int)
    assert isinstance(observability["matches_for_operating_day"], int)
