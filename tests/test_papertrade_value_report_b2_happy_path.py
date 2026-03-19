from __future__ import annotations

import json
from pathlib import Path
import sqlite3
import sys

import fastapi.concurrency
import fastapi.dependencies.utils
import fastapi.routing
import httpx
from joblib import dump
import pytest
import starlette.concurrency
import starlette.routing

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.append(str(BASE_DIR))

from backend import database  # noqa: E402
from backend.deps.auth import get_current_user  # noqa: E402
from backend.main import app  # noqa: E402
from backend.ml.b2.constants import FEATURE_NAMES, MARKET_CLASS_CONTRACTS, SCHEMA_VERSION  # noqa: E402
from backend.services.odds_snapshots_service import ensure_odds_snapshots_schema  # noqa: E402
from backend.services.papertrade_b2_model_registry import clear_registry_cache  # noqa: E402
from scripts.ingest_fixtures_results import create_table_and_indexes  # noqa: E402


@pytest.fixture()
def anyio_backend():
    return "asyncio"


@pytest.fixture()
async def api_client(monkeypatch, isolated_database):
    monkeypatch.setenv("SECRET_KEY", "test-secret-key")

    async def _run_direct(func, *args, **kwargs):
        return func(*args, **kwargs)

    monkeypatch.setattr(fastapi.routing, "run_in_threadpool", _run_direct)
    monkeypatch.setattr(fastapi.dependencies.utils, "run_in_threadpool", _run_direct)
    monkeypatch.setattr(fastapi.concurrency, "run_in_threadpool", _run_direct)
    monkeypatch.setattr(starlette.routing, "run_in_threadpool", _run_direct)
    monkeypatch.setattr(starlette.concurrency, "run_in_threadpool", _run_direct)

    app.dependency_overrides[get_current_user] = lambda: object()

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client

    app.dependency_overrides.pop(get_current_user, None)


def _insert_snapshot(
    conn: sqlite3.Connection,
    *,
    fixture_id: int,
    market_id: int,
    selection_key: str,
    provider_selection: str,
    odds: float,
    captured_at_utc: str,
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
            "match_1x2",
            None,
            str(selection_key),
            str(provider_selection),
            11,
            "1xBet",
            float(odds),
            str(captured_at_utc),
            0,
            "api_football",
            "{}",
        ),
    )


def _insert_fixture_result(
    conn: sqlite3.Connection,
    *,
    fixture_id: int,
    league_id: int,
    season: int,
    kickoff_utc: str,
    home_team: str,
    away_team: str,
    status: str,
    goals_home: int | None,
    goals_away: int | None,
) -> None:
    conn.execute(
        """
        INSERT INTO fixtures_results (
            fixture_id,
            league_id,
            season,
            kickoff_utc,
            home_team,
            away_team,
            status,
            goals_home,
            goals_away,
            updated_at_utc
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            int(fixture_id),
            int(league_id),
            int(season),
            str(kickoff_utc),
            str(home_team),
            str(away_team),
            str(status),
            goals_home,
            goals_away,
            "2026-02-15T00:00:00Z",
        ),
    )


class FixedThreeClassModel:
    def predict_proba(self, X):
        return [[0.72, 0.18, 0.10] for _ in range(len(X))]


def _write_market_1_artifacts(artifact_dir: Path) -> None:
    artifact_dir.mkdir(parents=True, exist_ok=True)

    contract = MARKET_CLASS_CONTRACTS[1]
    metadata = {
        "schema_version": SCHEMA_VERSION,
        "market_id": 1,
        "trained": True,
        "feature_names": list(FEATURE_NAMES),
        "class_order": list(contract["class_order"]),
        "label_to_int": dict(contract["label_to_int"]),
        "int_to_label": dict(contract["int_to_label"]),
        "last_n": 1,
    }
    bundle = {
        "model": FixedThreeClassModel(),
        "metadata": dict(metadata),
    }

    bundle_path = artifact_dir / "market_1_bundle.joblib"
    metadata_path = artifact_dir / "market_1_metadata.json"
    manifest_path = artifact_dir / "run_manifest.json"

    dump(bundle, bundle_path)
    metadata_path.write_text(json.dumps(metadata, ensure_ascii=True, indent=2), encoding="utf-8")
    manifest_path.write_text(
        json.dumps(
            {
                "schema_version": SCHEMA_VERSION,
                "version": SCHEMA_VERSION,
                "markets": {
                    "1": {
                        "status": "trained",
                        "trained": True,
                        "bundle_path": str(bundle_path),
                        "metadata_path": str(metadata_path),
                    }
                },
                "artifacts": {
                    "1": {
                        "status": "trained",
                        "bundle_path": str(bundle_path),
                        "metadata_path": str(metadata_path),
                    }
                },
            },
            ensure_ascii=True,
            indent=2,
        ),
        encoding="utf-8",
    )


@pytest.mark.anyio
async def test_value_report_uses_calibrated_b2_when_fixtures_results_present(monkeypatch, tmp_path, api_client):
    db_path = tmp_path / "value_report_b2_happy.db"
    artifact_dir = tmp_path / "b2_artifacts"

    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    monkeypatch.setenv("PAPERTRADE_B2_ARTIFACT_DIR", str(artifact_dir))
    monkeypatch.setenv("PAPERTRADE_B3_ARTIFACT_DIR", str(tmp_path / "no_b3"))

    clear_registry_cache()
    try:
        _write_market_1_artifacts(artifact_dir)

        target_fixture_id = 1388506
        with sqlite3.connect(db_path) as conn:
            ensure_odds_snapshots_schema(conn)
            create_table_and_indexes(conn)

            # Prior FT fixture ensures both Alpha and Beta have history for last_n=1.
            _insert_fixture_result(
                conn,
                fixture_id=1388400,
                league_id=78,
                season=2025,
                kickoff_utc="2026-02-14T00:00:00Z",
                home_team="Alpha",
                away_team="Beta",
                status="FT",
                goals_home=1,
                goals_away=0,
            )
            _insert_fixture_result(
                conn,
                fixture_id=target_fixture_id,
                league_id=78,
                season=2025,
                kickoff_utc="2026-02-15T00:00:00Z",
                home_team="Alpha",
                away_team="Beta",
                status="NS",
                goals_home=None,
                goals_away=None,
            )

            _insert_snapshot(
                conn,
                fixture_id=target_fixture_id,
                market_id=1,
                selection_key="home",
                provider_selection="Home",
                odds=2.10,
                captured_at_utc="2026-02-15T01:00:00Z",
            )
            _insert_snapshot(
                conn,
                fixture_id=target_fixture_id,
                market_id=1,
                selection_key="draw",
                provider_selection="Draw",
                odds=3.25,
                captured_at_utc="2026-02-15T01:00:00Z",
            )
            _insert_snapshot(
                conn,
                fixture_id=target_fixture_id,
                market_id=1,
                selection_key="away",
                provider_selection="Away",
                odds=3.60,
                captured_at_utc="2026-02-15T01:00:00Z",
            )
            conn.commit()

        response = await api_client.get(
            "/papertrade/value-report",
            params={
                "fixture_id": target_fixture_id,
                "bookmaker_id": 11,
                "source": "api_football",
                "prefer_is_closing": "false",
                "min_prob": 0.0,
            },
        )
        assert response.status_code == 200, response.text
        payload = response.json()

        assert payload["items"]
        assert any("model_source=calibrated_b2" in str(item.get("reason") or "") for item in payload["items"])
        assert all("model_source=heuristic_fallback" not in str(item.get("reason") or "") for item in payload["items"])
    finally:
        clear_registry_cache()
