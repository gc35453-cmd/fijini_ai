from __future__ import annotations

import json
import os
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional


ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.services import match_status_service

ENV_DATABASE_URL = os.getenv("DATABASE_URL")
if ENV_DATABASE_URL:
    if not ENV_DATABASE_URL.startswith("sqlite:///"):
        raise RuntimeError("DATABASE_URL must be sqlite:///... for this script.")
    raw_path = ENV_DATABASE_URL.replace("sqlite:///", "", 1)
    if not os.path.isabs(raw_path):
        raw_path = os.path.join(str(ROOT_DIR), raw_path)
    DATABASE_PATH = os.path.abspath(raw_path)
else:
    DATABASE_PATH = os.path.join(str(ROOT_DIR), "database", "fijini.db")


def _backup_db(path: str) -> str:
    """Create a simple filesystem backup of the SQLite DB before destructive ops."""
    import shutil

    ts = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    backup_path = f"{path}.{ts}.bak"
    shutil.copy2(path, backup_path)
    return backup_path


def _parse_kickoff_utc(value: Any) -> Optional[datetime]:
    """
    Parse API-style ISO8601 datetime (possibly with 'Z') into a naive UTC datetime.
    Mirrors the behaviour in backend.services.partidos_sync_service._parse_kickoff_utc.
    """
    if value is None:
        return None
    raw = str(value).strip()
    if not raw:
        return None
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed.replace(microsecond=0)


def _table_exists(conn: sqlite3.Connection, name: str) -> bool:
    cur = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name=?;",
        (name,),
    )
    return cur.fetchone() is not None


def rebuild_partidos_from_fixtures(conn: sqlite3.Connection, bundesliga_league_id: int = 78) -> None:
    conn.execute("PRAGMA foreign_keys=OFF;")

    cur = conn.cursor()

    if not _table_exists(conn, "fixtures_results"):
        print("❌ Table 'fixtures_results' does not exist. Run ingest_bundesliga_fixtures_results first.")
        return

    backup_count: Optional[int] = None
    if _table_exists(conn, "partidos_backup"):
        cur.execute("SELECT COUNT(*) FROM partidos_backup;")
        backup_count = cur.fetchone()[0]
        print(f"ℹ️ Existing 'partidos_backup' table found with {backup_count} rows. It will be preserved.")

    if _table_exists(conn, "partidos"):
        if _table_exists(conn, "partidos_backup") and backup_count is None:
            raise RuntimeError(
                "Found both 'partidos' and 'partidos_backup' tables; refusing to overwrite backup."
            )
        if not _table_exists(conn, "partidos_backup"):
            print("🔁 Renaming 'partidos' to 'partidos_backup'...")
            cur.execute("ALTER TABLE partidos RENAME TO partidos_backup;")

    if _table_exists(conn, "partidos"):
        raise RuntimeError("Table 'partidos' already exists after backup step; aborting for safety.")

    print("🆕 Creating fresh 'partidos' table...")
    cur.execute(
        """
        CREATE TABLE partidos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            match_id TEXT UNIQUE,
            equipo_local TEXT NOT NULL,
            equipo_visitante TEXT NOT NULL,
            fecha DATETIME NOT NULL,
            liga TEXT NULL,
            status TEXT NULL,
            stats_local TEXT NULL,
            stats_visitante TEXT NULL
        );
        """
    )

    cur.execute(
        "CREATE INDEX IF NOT EXISTS idx_partidos_match_id ON partidos (match_id);"
    )
    cur.execute(
        "CREATE INDEX IF NOT EXISTS idx_partidos_liga_fecha ON partidos (liga, fecha);"
    )

    print(f"📥 Loading fixtures_results for league_id={bundesliga_league_id}...")
    fixtures = cur.execute(
        """
        SELECT
            fixture_id,
            league_id,
            kickoff_utc,
            home_team,
            away_team,
            status,
            goals_home,
            goals_away
        FROM fixtures_results
        WHERE league_id = ?
        ORDER BY kickoff_utc ASC;
        """,
        (int(bundesliga_league_id),),
    ).fetchall()

    fixtures_seen = len(fixtures)
    inserted = 0
    skipped = 0

    for (
        fixture_id,
        league_id,
        kickoff_utc,
        home_team,
        away_team,
        status,
        goals_home,
        goals_away,
    ) in fixtures:
        match_id = str(fixture_id or "").strip()
        home_team = str(home_team or "").strip()
        away_team = str(away_team or "").strip()

        provider_status = match_status_service.normalize_provider_status(status)
        category = match_status_service.classify_provider_status(provider_status)
        if category == match_status_service.STATUS_CATEGORY_SCHED:
            status_str = "SCHED"
        elif category == match_status_service.STATUS_CATEGORY_LIVE:
            status_str = "LIVE"
        elif category == match_status_service.STATUS_CATEGORY_ENDED:
            status_str = "ENDED"
        elif match_status_service.is_incident_category(category):
            status_str = "INCIDENT"
        else:
            status_str = None

        kickoff_dt = _parse_kickoff_utc(kickoff_utc)

        if not match_id or not home_team or not away_team or kickoff_dt is None:
            skipped += 1
            continue

        liga_label = "Bundesliga" if int(league_id or 0) == int(bundesliga_league_id) else str(
            league_id or ""
        )

        stats_local = json.dumps({"goals": int(goals_home)}) if goals_home is not None else None
        stats_visitante = (
            json.dumps({"goals": int(goals_away)}) if goals_away is not None else None
        )

        cur.execute(
            """
            INSERT INTO partidos (
                match_id,
                equipo_local,
                equipo_visitante,
                fecha,
                liga,
                status,
                stats_local,
                stats_visitante
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                match_id,
                home_team,
                away_team,
                kickoff_dt,
                liga_label,
                status_str,
                stats_local,
                stats_visitante,
            ),
        )
        inserted += 1

    conn.commit()
    conn.execute("PRAGMA foreign_keys=ON;")

    if backup_count is None and _table_exists(conn, "partidos_backup"):
        cur.execute("SELECT COUNT(*) FROM partidos_backup;")
        backup_count = cur.fetchone()[0]

    print(
        "✅ Rebuild completed: "
        f"fixtures_seen={fixtures_seen} inserted={inserted} skipped={skipped} "
        f"backup_rows={backup_count or 0}"
    )


def main() -> None:
    if not os.path.exists(DATABASE_PATH):
        print(f"❌ Database file not found at {DATABASE_PATH}")
        raise SystemExit(1)

    backup_path = _backup_db(DATABASE_PATH)
    print(f"🛡️ Backup created at: {backup_path}")

    with sqlite3.connect(DATABASE_PATH) as conn:
        rebuild_partidos_from_fixtures(conn=conn, bundesliga_league_id=78)


if __name__ == "__main__":
    main()

