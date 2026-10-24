from __future__ import annotations

from datetime import datetime, timezone
import sqlite3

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


def test_process_claimed_run_marks_warning_when_step_has_embedded_errors(monkeypatch, isolated_database) -> None:
    del isolated_database
    monkeypatch.setattr(pipeline_runs_service, "_start_worker_if_needed", lambda: None)
    monkeypatch.setattr(
        pipeline_runs_service.pipeline_alerts_service,
        "dispatch_operational_alert",
        lambda observability: {
            "enabled": True,
            "sent": False,
            "reason": "test",
            "alerts": observability.get("alerts", []),
        },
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
        lambda operating_day_utc, dry_run: (
            "success",
            {
                "operating_day_utc": operating_day_utc,
                "dry_run": dry_run,
                "bookmaker_11": {"status": "ok", "requested": 2, "processed": 1, "errors": [{"fixture_id": 1}]},
                "bookmaker_4": {"status": "ok", "requested": 2, "processed": 2, "errors": []},
            },
        ),
    )
    monkeypatch.setattr(
        pipeline_runs_service,
        "_step_prefetch_upcoming_odds",
        lambda operating_day_utc, dry_run: ("success", {"fixture_ids_count": 0}),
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
        "_step_ingest_fixture_statistics",
        lambda dry_run: ("success", {"errors": 0}),
    )
    monkeypatch.setattr(
        pipeline_runs_service,
        "_step_settle_paper_bets",
        lambda dry_run: ("success", {"dry_run": dry_run}),
    )
    monkeypatch.setattr(
        pipeline_runs_service,
        "_step_capture_clv",
        lambda dry_run: ("success", {"clv_backfilled": 0}),
    )
    monkeypatch.setattr(
        pipeline_runs_service,
        "_step_check_calibration",
        lambda dry_run: ("success", {"calibration_drift": False}),
    )
    monkeypatch.setattr(
        pipeline_runs_service,
        "cleanup_old_data",
        lambda retention_days=None: {"pipeline_runs": 0, "pipeline_alert_events": 0, "api_cache": 0},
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

    pipeline_runs_service._process_claimed_run(claimed)  # type: ignore[attr-defined]

    completed = pipeline_runs_service.get_pipeline_run(int(run["id"]))
    assert completed is not None
    assert completed["status"] == "warning"
    assert completed["summary"]["success"] is True
    assert completed["summary"]["degraded"] is True
    assert completed["summary"]["warning_step_count"] >= 1
    sync_step = next(step for step in completed["summary"]["steps"] if step["name"] == "sync_odds_snapshots")
    assert sync_step["status"] == "warning"


def test_step_sync_odds_surfaces_incompatible_fixture_ids_in_summary(monkeypatch, isolated_database) -> None:
    del isolated_database
    with sqlite3.connect(pipeline_runs_service._db_path()) as conn:  # type: ignore[attr-defined]
        conn.execute(
            """
            CREATE TABLE fixtures_results (
                fixture_id INTEGER PRIMARY KEY,
                home_team TEXT,
                away_team TEXT,
                status TEXT,
                kickoff_utc TEXT
            )
            """
        )
        conn.executemany(
            """
            INSERT INTO fixtures_results (fixture_id, home_team, away_team, status, kickoff_utc)
            VALUES (?, ?, ?, ?, ?)
            """,
            [
                (12001, "Home A", "Away A", "NS", "2026-04-05T15:30:00Z"),
                (1234567890123, "Home B", "Away B", "NS", "2026-04-05T18:00:00Z"),
            ],
        )
        conn.commit()

    calls: list[tuple[int, int | None]] = []

    def _fake_get_prematch_odds(fixture_id: int, bookmaker_id: int | None = None):
        calls.append((int(fixture_id), int(bookmaker_id) if bookmaker_id is not None else None))
        return {
            "payload": {
                "response": [
                    {
                        "fixture": {"id": fixture_id},
                        "bookmakers": [
                            {
                                "id": bookmaker_id,
                                "name": "Bookmaker",
                                "bets": [
                                    {
                                        "id": 1,
                                        "name": "Match Winner",
                                        "values": [
                                            {"value": "Home A", "odd": "1.90"},
                                            {"value": "X", "odd": "3.20"},
                                            {"value": "Away A", "odd": "4.00"},
                                        ],
                                    }
                                ],
                            }
                        ],
                    }
                ]
            },
            "api_error": None,
            "api_calls": 1,
            "rate_limited": False,
        }

    monkeypatch.setattr(
        pipeline_runs_service.unified_data_source,
        "DATA_SOURCE_MODE",
        "api_football",
        raising=False,
    )
    monkeypatch.setattr(
        pipeline_runs_service.unified_data_source,
        "get_prematch_odds",
        _fake_get_prematch_odds,
    )

    step_status, details = pipeline_runs_service._step_sync_odds("2026-04-05", dry_run=False)  # type: ignore[attr-defined]

    assert step_status == "success"
    assert details["fixture_ids_count"] == 2
    assert details["eligible_fixture_ids_count"] == 1
    assert details["incompatible_fixture_ids_count"] == 1
    assert details["incompatible_fixture_ids"] == [1234567890123]
    assert details["provider_fixture_id_constraint"] == "fixture_id_digits <= 10 for odds lookup"
    assert details["bookmakers_with_warnings"] == ["bookmaker_11", "bookmaker_4"]
    assert details["bookmaker_11"]["status"] == "warning"
    assert details["bookmaker_11"]["eligible"] == 1
    assert details["bookmaker_11"]["incompatible_fixture_ids_count"] == 1
    assert details["bookmaker_11"]["remote_error_count"] == 0
    assert details["bookmaker_4"]["status"] == "warning"
    assert details["bookmaker_4"]["eligible"] == 1
    assert calls == [(12001, 11), (12001, 4)]


def test_step_ingest_fixture_statistics_prioritizes_pending_stats_recovery(monkeypatch, isolated_database) -> None:
    del isolated_database
    monkeypatch.setenv("FIXTURE_STATS_MAX_API_CALLS", "1")

    kickoff_recent = datetime.now(timezone.utc).strftime("%Y-%m-%dT12:00:00Z")
    with sqlite3.connect(pipeline_runs_service._db_path()) as conn:  # type: ignore[attr-defined]
        conn.execute(
            """
            CREATE TABLE fixtures_results (
                fixture_id INTEGER PRIMARY KEY,
                home_team TEXT,
                away_team TEXT,
                status TEXT,
                kickoff_utc TEXT
            )
            """
        )
        conn.executemany(
            """
            INSERT INTO fixtures_results (fixture_id, home_team, away_team, status, kickoff_utc)
            VALUES (?, ?, ?, ?, ?)
            """,
            [
                (9101, "Priority Home", "Priority Away", "FT", kickoff_recent),
                (9102, "Other Home", "Other Away", "FT", kickoff_recent),
            ],
        )
        pipeline_runs_service.fixture_statistics_service.ensure_fixture_statistics_schema(conn)
        pipeline_runs_service.ensure_paper_bets_schema(conn)
        conn.execute(
            """
            INSERT INTO fixture_statistics (fixture_id, team_id, team_name, corner_kicks, yellow_cards, ingested_at_utc)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (9101, 1, "Priority Home", 5, 2, "2026-03-31T00:00:00Z"),
        )
        conn.execute(
            """
            INSERT INTO paper_bets (
                snapshot_date, fixture_id, market_id, market_name, selection,
                bookmaker_exec_id, bookmaker_exec_name, odd_exec,
                kickoff_utc, status_at_pick, picked_at_utc, execution_status
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "2026-03-31",
                9101,
                45,
                "Corners Over/Under",
                "Over 9.5",
                11,
                "1xBet",
                2.0,
                kickoff_recent,
                "FT",
                "2026-03-31T10:00:00Z",
                "pending_execution",
            ),
        )
        conn.commit()

    calls: list[int] = []

    def _fake_get_fixture_statistics(fixture_id: int, home_api_id=None, away_api_id=None):
        calls.append(int(fixture_id))
        return [
            {
                "team": {"id": 1, "name": "Priority Home"},
                "statistics": [
                    {"type": "Corner Kicks", "value": 5},
                    {"type": "Yellow Cards", "value": 2},
                ],
            },
            {
                "team": {"id": 2, "name": "Priority Away"},
                "statistics": [
                    {"type": "Corner Kicks", "value": 6},
                    {"type": "Yellow Cards", "value": 1},
                ],
            },
        ]

    monkeypatch.setattr(
        pipeline_runs_service.unified_data_source,
        "get_fixture_statistics",
        _fake_get_fixture_statistics,
    )

    step_status, details = pipeline_runs_service._step_ingest_fixture_statistics(dry_run=False)  # type: ignore[attr-defined]

    assert step_status == "success"
    assert details["priority_pending_stats_candidates"] == 1
    assert details["priority_fixture_ids"] == [9101]
    assert details["priority_fixture_ids_selected"] == [9101]
    assert details["priority_fixture_ids_deferred"] == []
    assert details["priority_missing_corners_fixture_ids"] == [9101]
    assert details["remaining_priority_fixture_ids"] == []
    assert details["processed"] == 1
    assert calls == [9101]

    with sqlite3.connect(pipeline_runs_service._db_path()) as conn:  # type: ignore[attr-defined]
        row = conn.execute(
            "SELECT COUNT(*), SUM(CASE WHEN corner_kicks IS NOT NULL THEN 1 ELSE 0 END) FROM fixture_statistics WHERE fixture_id = ?",
            (9101,),
        ).fetchone()
    assert row == (2, 2)
