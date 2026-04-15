"""Tests for backend.league_registry.resolve_season and pipeline integration."""
import sys
from datetime import date
from pathlib import Path
from unittest.mock import MagicMock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.league_registry import resolve_season


# ---------------------------------------------------------------------------
# Unit: resolve_season helper
# ---------------------------------------------------------------------------

def test_european_league_uses_env_season(monkeypatch):
    """Cross-year leagues (e.g. Bundesliga) use SEASON env var."""
    monkeypatch.setenv("SEASON", "2025")
    assert resolve_season(78) == 2025  # Bundesliga
    assert resolve_season(39) == 2025  # Premier League


def test_brasileirao_uses_reference_year(monkeypatch):
    """Brasileirão (calendar-year) season = reference date year."""
    monkeypatch.setenv("SEASON", "2025")
    assert resolve_season(71, reference_date=date(2026, 4, 8)) == 2026
    assert resolve_season(71, reference_date=date(2025, 11, 1)) == 2025


def test_brasileirao_defaults_to_current_year(monkeypatch):
    """Without reference_date, uses date.today().year."""
    monkeypatch.setenv("SEASON", "2025")
    season = resolve_season(71)
    assert season == date.today().year


def test_unknown_league_uses_env_season(monkeypatch):
    """Unknown leagues fall back to SEASON env var."""
    monkeypatch.setenv("SEASON", "2025")
    assert resolve_season(9999) == 2025


# ---------------------------------------------------------------------------
# Integration: pipeline steps pass operating_day_utc to resolve_season
# ---------------------------------------------------------------------------

class TestPipelineSeasonIntegration:
    """Verify _step_ingest_fixtures_results and _step_compute_signals
    derive season from operating_day_utc, not date.today()."""

    def test_ingest_passes_operating_day_to_resolve_season(self, monkeypatch, isolated_database):
        del isolated_database

        from backend.services import pipeline_runs_service

        monkeypatch.setenv("SEASON", "2025")
        monkeypatch.setenv("API_FOOTBALL_KEY", "test_key")
        # Only Brasileirão + Bundesliga for this test
        monkeypatch.setattr(
            "backend.config.get_pipeline_league_ids", lambda: [71, 78],
        )

        seasons_used = {}

        def _fake_ingest(config):
            seasons_used[config.league_id] = config.season
            return {"fixtures_processed": 0, "rows_inserted": 0, "rows_updated": 0}

        monkeypatch.setattr(
            pipeline_runs_service.ingest_script, "ingest", _fake_ingest,
        )

        # operating_day = 2026-04-08 → Brasileirão should get season=2026
        pipeline_runs_service._step_ingest_fixtures_results("2026-04-08", dry_run=False)
        assert seasons_used[71] == 2026, f"Brasileirão got {seasons_used[71]}, expected 2026"
        assert seasons_used[78] == 2025, f"Bundesliga got {seasons_used[78]}, expected 2025"

    def test_ingest_historical_rerun_uses_correct_season(self, monkeypatch, isolated_database):
        del isolated_database

        from backend.services import pipeline_runs_service

        monkeypatch.setenv("SEASON", "2025")
        monkeypatch.setenv("API_FOOTBALL_KEY", "test_key")
        monkeypatch.setattr(
            "backend.config.get_pipeline_league_ids", lambda: [71],
        )

        seasons_used = {}

        def _fake_ingest(config):
            seasons_used[config.league_id] = config.season
            return {"fixtures_processed": 0, "rows_inserted": 0, "rows_updated": 0}

        monkeypatch.setattr(
            pipeline_runs_service.ingest_script, "ingest", _fake_ingest,
        )

        # Rerun for 2025-11-15 → Brasileirão season=2025
        pipeline_runs_service._step_ingest_fixtures_results("2025-11-15", dry_run=False)
        assert seasons_used[71] == 2025

    def test_compute_signals_passes_operating_day_to_resolve_season(self, monkeypatch, isolated_database):
        del isolated_database

        from backend.services import pipeline_runs_service

        monkeypatch.setenv("SEASON", "2025")
        monkeypatch.setattr(
            "backend.config.get_pipeline_league_ids", lambda: [71, 78],
        )

        seasons_used = {}

        def _fake_compute(conn, *, snapshot_date, league_id, season, exec_book_ids, source):
            seasons_used[league_id] = season
            return {"rows_upserted": 0}

        monkeypatch.setattr(
            pipeline_runs_service.compute_signals, "compute_and_upsert", _fake_compute,
        )

        pipeline_runs_service._step_compute_signals("2026-04-08", dry_run=False)
        assert seasons_used[71] == 2026
        assert seasons_used[78] == 2025
