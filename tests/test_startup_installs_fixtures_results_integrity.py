import importlib
from pathlib import Path
import sqlite3
import sys

import fastapi.concurrency
import fastapi.dependencies.utils
import fastapi.routing
from fastapi.testclient import TestClient
import starlette.concurrency
import starlette.routing

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.append(str(BASE_DIR))

from scripts.ingest_bundesliga_fixtures_results import create_table_and_indexes  # noqa: E402


def test_startup_installs_fixtures_results_integrity_triggers(monkeypatch, tmp_path):
    db_path = (tmp_path / "startup_integrity.db").resolve()
    db_url = f"sqlite:////{db_path}"

    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("ML_ENABLED", "false")
    monkeypatch.setenv("SECRET_KEY", "test-secret-key")
    monkeypatch.setenv("ALLOWED_ORIGINS", '["http://localhost:5173"]')

    with sqlite3.connect(str(db_path)) as conn:
        create_table_and_indexes(conn)
        conn.commit()

    import backend as backend_pkg

    for attr in ("main", "database", "models"):
        if hasattr(backend_pkg, attr):
            delattr(backend_pkg, attr)
    for module_name in ("backend.main", "backend.database", "backend.models"):
        sys.modules.pop(module_name, None)

    database_module = importlib.import_module("backend.database")
    database_module = importlib.reload(database_module)
    main_module = importlib.import_module("backend.main")
    main_module = importlib.reload(main_module)

    async def _run_direct(func, *args, **kwargs):
        return func(*args, **kwargs)

    monkeypatch.setattr(fastapi.routing, "run_in_threadpool", _run_direct)
    monkeypatch.setattr(fastapi.dependencies.utils, "run_in_threadpool", _run_direct)
    monkeypatch.setattr(fastapi.concurrency, "run_in_threadpool", _run_direct)
    monkeypatch.setattr(starlette.routing, "run_in_threadpool", _run_direct)
    monkeypatch.setattr(starlette.concurrency, "run_in_threadpool", _run_direct)

    client = TestClient(main_module.app)
    try:
        main_module.on_startup()
    finally:
        client.close()

    with sqlite3.connect(str(db_path)) as conn:
        rows = conn.execute(
            """
            SELECT name
            FROM sqlite_master
            WHERE type = 'trigger' AND tbl_name = 'fixtures_results'
            ORDER BY name
            """
        ).fetchall()

    trigger_names = [str(row[0]) for row in rows]
    assert "trg_fixtures_results_goals_null_non_final_ai" in trigger_names
    assert "trg_fixtures_results_goals_null_non_final_au" in trigger_names
