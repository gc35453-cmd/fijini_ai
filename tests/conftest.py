import os
import sqlite3
import sys
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

# Ensure the project root is on sys.path so "import backend" always works,
# regardless of how/where pytest is invoked.
_PROJECT_ROOT = str(Path(__file__).resolve().parents[1])
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)


def _default_test_db_path() -> Path:
    return Path(tempfile.gettempdir()) / "fijini_pytest_default.db"


def _resolve_sqlite_target(database_value) -> Path | None:
    if database_value in (None, ":memory:"):
        return None
    if isinstance(database_value, os.PathLike):
        return Path(database_value).expanduser().resolve()
    if isinstance(database_value, str):
        if database_value.startswith("file:"):
            return None
        return Path(database_value).expanduser().resolve()
    return None


def pytest_configure():
    # Cargar .env si existe (opcional)
    try:
        from dotenv import load_dotenv
        root = Path(__file__).resolve().parents[1]
        load_dotenv(root / ".env", override=False)
    except Exception:
        pass

    # Garantizar variables mínimas para que el import no explote
    os.environ.setdefault("SECRET_KEY", "test-secret-key")
    os.environ.setdefault("ML_ENABLED", "true")
    default_db_path = _default_test_db_path()
    try:
        default_db_path.unlink(missing_ok=True)
    except Exception:
        pass
    os.environ.setdefault("DATABASE_PATH", str(default_db_path))
    os.environ.setdefault("DATABASE_URL", f"sqlite:///{default_db_path}")


@pytest.fixture(autouse=True)
def guard_repo_database_access(monkeypatch):
    repo_db = (Path(_PROJECT_ROOT) / "database" / "fijini.db").resolve()
    original_connect = sqlite3.connect

    def _guarded_connect(database_value, *args, **kwargs):
        target = _resolve_sqlite_target(database_value)
        if target is not None and target == repo_db:
            raise AssertionError(
                "Tests must not access repository DB file database/fijini.db"
            )
        return original_connect(database_value, *args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", _guarded_connect)
    yield


@pytest.fixture()
def isolated_database(tmp_path, monkeypatch):
    from backend import database

    db_path = tmp_path / "fijini_test.db"
    db_url = f"sqlite:///{db_path}"

    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    monkeypatch.setenv("DATABASE_URL", db_url)

    engine = create_engine(db_url, connect_args={"check_same_thread": False})
    test_session_local = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    monkeypatch.setattr(database, "DATABASE_PATH", str(db_path), raising=False)
    monkeypatch.setattr(database, "DATABASE_URL", db_url, raising=False)
    monkeypatch.setattr(database, "engine", engine, raising=False)
    monkeypatch.setattr(database, "SessionLocal", test_session_local, raising=False)

    database.init_db()
    try:
        yield db_path
    finally:
        engine.dispose()


@pytest.fixture()
def client(isolated_database):
    from backend.main import app

    return TestClient(app)


def pytest_collection_modifyitems(config, items):
    """
    Mark endpoint/integration tests that exercise the ASGI app runtime.

    Heuristic:
    - tests using the synchronous FastAPI TestClient fixture (`client`)
    - tests using async ASGI clients (`api_client`)
    """
    del config  # unused in this hook
    for item in items:
        fixture_names = set(getattr(item, "fixturenames", ()))
        if "client" in fixture_names or "api_client" in fixture_names:
            item.add_marker(pytest.mark.http_integration)
