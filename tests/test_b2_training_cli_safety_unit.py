import sqlite3
import sys
from pathlib import Path

import pytest

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.append(str(BASE_DIR))

from backend.ml.train_b2_models import ensure_existing_sqlite_db_path, open_readonly_sqlite


def test_missing_db_path_fails_fast_and_does_not_create_file(tmp_path) -> None:
    missing = tmp_path / "missing_b2_train.db"
    assert not missing.exists()

    with pytest.raises(FileNotFoundError):
        ensure_existing_sqlite_db_path(str(missing))

    assert not missing.exists()


def test_readonly_sqlite_connection_rejects_writes(tmp_path) -> None:
    db_path = tmp_path / "readonly_train.db"
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE fixtures_results (
                fixture_id INTEGER PRIMARY KEY,
                league_id INTEGER NOT NULL,
                season INTEGER NOT NULL,
                kickoff_utc TEXT,
                home_team TEXT,
                away_team TEXT,
                status TEXT,
                goals_home INTEGER,
                goals_away INTEGER
            )
            """
        )
        conn.commit()

    resolved = ensure_existing_sqlite_db_path(str(db_path))
    with open_readonly_sqlite(resolved) as conn:
        count = conn.execute("SELECT COUNT(*) FROM fixtures_results").fetchone()[0]
        assert count == 0
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("CREATE TABLE should_fail (id INTEGER PRIMARY KEY)")
