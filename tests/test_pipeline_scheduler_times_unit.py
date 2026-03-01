"""Unit tests for multi-time pipeline scheduler support.

Covers:
- _parse_scheduler_times_utc() with PIPELINE_SCHEDULER_TIMES_UTC (plural)
- Backward compatibility with PIPELINE_SCHEDULER_TIME_UTC (singular)
- Deduplication, fallback defaults, and malformed input handling
- start_pipeline_scheduler() registering multiple cron jobs
- scheduler_status() reporting all scheduled times
"""
from __future__ import annotations

import sys
from datetime import time as dt_time
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.append(str(BASE_DIR))

from backend.services import pipeline_runs_service  # noqa: E402


# ---------------------------------------------------------------------------
# _parse_scheduler_times_utc
# ---------------------------------------------------------------------------


class TestParseSchedulerTimesUtc:
    """Tests for the multi-time parser."""

    def test_plural_env_single_time(self, monkeypatch):
        monkeypatch.setenv("PIPELINE_SCHEDULER_TIMES_UTC", "14:15")
        monkeypatch.delenv("PIPELINE_SCHEDULER_TIME_UTC", raising=False)
        result = pipeline_runs_service._parse_scheduler_times_utc()
        assert result == [dt_time(14, 15)]

    def test_plural_env_multiple_times(self, monkeypatch):
        monkeypatch.setenv("PIPELINE_SCHEDULER_TIMES_UTC", "14:15,20:00")
        monkeypatch.delenv("PIPELINE_SCHEDULER_TIME_UTC", raising=False)
        result = pipeline_runs_service._parse_scheduler_times_utc()
        assert result == [dt_time(14, 15), dt_time(20, 0)]

    def test_plural_env_with_whitespace(self, monkeypatch):
        monkeypatch.setenv("PIPELINE_SCHEDULER_TIMES_UTC", "  08:30 , 16:45 , 23:00  ")
        result = pipeline_runs_service._parse_scheduler_times_utc()
        assert result == [dt_time(8, 30), dt_time(16, 45), dt_time(23, 0)]

    def test_plural_env_deduplicates(self, monkeypatch):
        monkeypatch.setenv("PIPELINE_SCHEDULER_TIMES_UTC", "14:15,20:00,14:15")
        result = pipeline_runs_service._parse_scheduler_times_utc()
        assert result == [dt_time(14, 15), dt_time(20, 0)]

    def test_fallback_to_singular_env(self, monkeypatch):
        monkeypatch.delenv("PIPELINE_SCHEDULER_TIMES_UTC", raising=False)
        monkeypatch.setenv("PIPELINE_SCHEDULER_TIME_UTC", "18:05")
        result = pipeline_runs_service._parse_scheduler_times_utc()
        assert result == [dt_time(18, 5)]

    def test_fallback_to_default_when_neither_set(self, monkeypatch):
        monkeypatch.delenv("PIPELINE_SCHEDULER_TIMES_UTC", raising=False)
        monkeypatch.delenv("PIPELINE_SCHEDULER_TIME_UTC", raising=False)
        result = pipeline_runs_service._parse_scheduler_times_utc()
        assert result == [dt_time(3, 15)]

    def test_plural_takes_precedence_over_singular(self, monkeypatch):
        monkeypatch.setenv("PIPELINE_SCHEDULER_TIMES_UTC", "10:00,22:00")
        monkeypatch.setenv("PIPELINE_SCHEDULER_TIME_UTC", "18:05")
        result = pipeline_runs_service._parse_scheduler_times_utc()
        assert result == [dt_time(10, 0), dt_time(22, 0)]

    def test_invalid_time_raises(self, monkeypatch):
        monkeypatch.setenv("PIPELINE_SCHEDULER_TIMES_UTC", "14:15,25:00")
        with pytest.raises(ValueError, match="HH:MM"):
            pipeline_runs_service._parse_scheduler_times_utc()

    def test_empty_plural_falls_back_to_singular(self, monkeypatch):
        monkeypatch.setenv("PIPELINE_SCHEDULER_TIMES_UTC", "   ")
        monkeypatch.setenv("PIPELINE_SCHEDULER_TIME_UTC", "07:30")
        result = pipeline_runs_service._parse_scheduler_times_utc()
        assert result == [dt_time(7, 30)]

    def test_trailing_comma_ignored(self, monkeypatch):
        monkeypatch.setenv("PIPELINE_SCHEDULER_TIMES_UTC", "14:15,20:00,")
        result = pipeline_runs_service._parse_scheduler_times_utc()
        assert result == [dt_time(14, 15), dt_time(20, 0)]


# ---------------------------------------------------------------------------
# start_pipeline_scheduler — job registration
# ---------------------------------------------------------------------------


class TestStartPipelineSchedulerMultiTime:
    """Verify that start_pipeline_scheduler registers one cron job per time."""

    @pytest.fixture(autouse=True)
    def _cleanup_scheduler(self):
        pipeline_runs_service.stop_pipeline_scheduler()
        yield
        pipeline_runs_service.stop_pipeline_scheduler()

    def test_registers_multiple_jobs(self, monkeypatch):
        monkeypatch.setenv("PIPELINE_SCHEDULER_ENABLED", "true")
        monkeypatch.setenv("PIPELINE_SCHEDULER_TIMES_UTC", "14:15,20:00")

        pipeline_runs_service.start_pipeline_scheduler()

        scheduler = pipeline_runs_service._SCHEDULER
        assert scheduler is not None

        job_ids = sorted(job.id for job in scheduler.get_jobs())
        assert job_ids == [
            "daily_pipeline_operating_run_0",
            "daily_pipeline_operating_run_1",
        ]

    def test_registers_single_job_for_singular_env(self, monkeypatch):
        monkeypatch.setenv("PIPELINE_SCHEDULER_ENABLED", "true")
        monkeypatch.delenv("PIPELINE_SCHEDULER_TIMES_UTC", raising=False)
        monkeypatch.setenv("PIPELINE_SCHEDULER_TIME_UTC", "18:05")

        pipeline_runs_service.start_pipeline_scheduler()

        scheduler = pipeline_runs_service._SCHEDULER
        assert scheduler is not None

        jobs = scheduler.get_jobs()
        assert len(jobs) == 1
        assert jobs[0].id == "daily_pipeline_operating_run_0"

    def test_disabled_scheduler_no_jobs(self, monkeypatch):
        monkeypatch.setenv("PIPELINE_SCHEDULER_ENABLED", "false")
        monkeypatch.setenv("PIPELINE_SCHEDULER_TIMES_UTC", "14:15,20:00")

        pipeline_runs_service.start_pipeline_scheduler()

        assert pipeline_runs_service._SCHEDULER is None


# ---------------------------------------------------------------------------
# scheduler_status — multi-time reporting
# ---------------------------------------------------------------------------


class TestSchedulerStatusMultiTime:
    """Verify scheduler_status reports all scheduled times."""

    @pytest.fixture(autouse=True)
    def _cleanup_scheduler(self):
        pipeline_runs_service.stop_pipeline_scheduler()
        yield
        pipeline_runs_service.stop_pipeline_scheduler()

    def test_status_reports_all_times(self, monkeypatch):
        monkeypatch.setenv("PIPELINE_SCHEDULER_ENABLED", "true")
        monkeypatch.setenv("PIPELINE_SCHEDULER_TIMES_UTC", "14:15,20:00")

        pipeline_runs_service.start_pipeline_scheduler()

        status = pipeline_runs_service.scheduler_status()
        assert status["enabled"] is True
        assert status["running"] is True
        assert status["next_run_utc"] is not None
        assert len(status["scheduled_times_utc"]) == 2

    def test_status_when_disabled(self, monkeypatch):
        monkeypatch.setenv("PIPELINE_SCHEDULER_ENABLED", "false")

        status = pipeline_runs_service.scheduler_status()
        assert status["enabled"] is False
        assert status["running"] is False
        assert status["next_run_utc"] is None
        assert status["scheduled_times_utc"] == []
