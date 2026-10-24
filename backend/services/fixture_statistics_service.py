from __future__ import annotations

import logging
import re
import sqlite3
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)


def ensure_fixture_statistics_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS fixture_statistics (
            fixture_id INTEGER NOT NULL,
            team_id INTEGER NOT NULL,
            team_name TEXT NOT NULL,
            shots_on_goal INTEGER,
            total_shots INTEGER,
            ball_possession REAL,
            corner_kicks INTEGER,
            yellow_cards INTEGER,
            red_cards INTEGER,
            expected_goals REAL,
            pass_accuracy REAL,
            fouls INTEGER,
            ingested_at_utc TEXT NOT NULL,
            PRIMARY KEY (fixture_id, team_id)
        )
        """
    )
    # Migrate existing tables missing the fouls column.
    try:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(fixture_statistics)").fetchall()}
        if "fouls" not in cols:
            conn.execute("ALTER TABLE fixture_statistics ADD COLUMN fouls INTEGER")
    except sqlite3.OperationalError:
        pass


def _parse_percentage(raw: Any) -> Optional[float]:
    """Parse a percentage string like '64%' into 64.0. Returns None on failure."""
    if raw is None:
        return None
    s = str(raw).strip()
    if not s or s.lower() == "null":
        return None
    m = re.match(r"^([0-9]+(?:\.[0-9]+)?)\s*%?$", s)
    if m:
        return float(m.group(1))
    try:
        return float(s)
    except (ValueError, TypeError):
        return None


def _parse_int(raw: Any) -> Optional[int]:
    """Parse an integer value, returning None on failure."""
    if raw is None:
        return None
    try:
        return int(raw)
    except (ValueError, TypeError):
        return None


def _parse_float(raw: Any) -> Optional[float]:
    """Parse a float value, returning None on failure."""
    if raw is None:
        return None
    s = str(raw).strip()
    if not s or s.lower() == "null":
        return None
    try:
        return float(s)
    except (ValueError, TypeError):
        return None


def parse_api_team_statistics(team_block: Dict[str, Any]) -> Dict[str, Any]:
    """Extract statistics from an API-Football team statistics block.

    The API response for ``fixtures/statistics`` returns a list of team blocks,
    each with ``team`` (id, name) and ``statistics`` (list of {type, value}).
    """
    team_info = team_block.get("team", {})
    team_id = team_info.get("id")
    team_name = team_info.get("name", "")

    stats_list = team_block.get("statistics", [])
    stats_map: Dict[str, Any] = {}
    for item in stats_list:
        stat_type = str(item.get("type", "")).strip()
        stat_value = item.get("value")
        if stat_type:
            stats_map[stat_type] = stat_value

    return {
        "team_id": team_id,
        "team_name": str(team_name),
        "shots_on_goal": _parse_int(stats_map.get("Shots on Goal")),
        "total_shots": _parse_int(stats_map.get("Total Shots")),
        "ball_possession": _parse_percentage(stats_map.get("Ball Possession")),
        "corner_kicks": _parse_int(stats_map.get("Corner Kicks")),
        "yellow_cards": _parse_int(stats_map.get("Yellow Cards")),
        "red_cards": _parse_int(stats_map.get("Red Cards")),
        "expected_goals": _parse_float(
            stats_map.get("expected_goals") or stats_map.get("Expected Goals")
        ),
        "pass_accuracy": _parse_percentage(stats_map.get("Passes %")),
        "fouls": _parse_int(stats_map.get("Fouls")),
    }


def upsert_fixture_statistics(
    conn: sqlite3.Connection,
    fixture_id: int,
    team_id: int,
    stats: Dict[str, Any],
    ingested_at_utc: str,
) -> None:
    """Insert or replace a single team's statistics for a fixture (idempotent)."""
    conn.execute(
        """
        INSERT OR REPLACE INTO fixture_statistics
            (fixture_id, team_id, team_name,
             shots_on_goal, total_shots, ball_possession,
             corner_kicks, yellow_cards, red_cards,
             expected_goals, pass_accuracy, fouls, ingested_at_utc)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            int(fixture_id),
            int(team_id),
            str(stats.get("team_name", "")),
            stats.get("shots_on_goal"),
            stats.get("total_shots"),
            stats.get("ball_possession"),
            stats.get("corner_kicks"),
            stats.get("yellow_cards"),
            stats.get("red_cards"),
            stats.get("expected_goals"),
            stats.get("pass_accuracy"),
            stats.get("fouls"),
            str(ingested_at_utc),
        ),
    )


def ingest_statistics_for_fixture(
    conn: sqlite3.Connection,
    fixture_id: int,
    api_response: list,
    ingested_at_utc: Optional[str] = None,
) -> int:
    """Parse and persist statistics for one fixture from the API response.

    Returns the number of team rows upserted (typically 2).
    """
    if ingested_at_utc is None:
        ingested_at_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    count = 0
    for team_block in api_response:
        parsed = parse_api_team_statistics(team_block)
        team_id = parsed.get("team_id")
        if team_id is None:
            continue
        upsert_fixture_statistics(
            conn,
            fixture_id=fixture_id,
            team_id=int(team_id),
            stats=parsed,
            ingested_at_utc=ingested_at_utc,
        )
        count += 1
    return count


def get_fixture_ids_missing_statistics(
    conn: sqlite3.Connection,
    fixture_ids: List[int],
) -> List[int]:
    """Return the subset of fixture_ids that have no rows in fixture_statistics."""
    if not fixture_ids:
        return []

    ensure_fixture_statistics_schema(conn)
    placeholders = ",".join("?" for _ in fixture_ids)
    existing = conn.execute(
        f"SELECT DISTINCT fixture_id FROM fixture_statistics WHERE fixture_id IN ({placeholders})",
        list(fixture_ids),
    ).fetchall()
    existing_set = {row[0] for row in existing}
    return [fid for fid in fixture_ids if fid not in existing_set]


def load_statistics_for_fixtures(
    conn: sqlite3.Connection,
    fixture_ids: Optional[List[int]] = None,
) -> List[Dict[str, Any]]:
    """Load fixture_statistics rows, optionally filtered by fixture_ids."""
    ensure_fixture_statistics_schema(conn)
    prev_factory = conn.row_factory
    conn.row_factory = sqlite3.Row
    try:
        if fixture_ids:
            placeholders = ",".join("?" for _ in fixture_ids)
            rows = conn.execute(
                f"SELECT * FROM fixture_statistics WHERE fixture_id IN ({placeholders})",
                list(fixture_ids),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM fixture_statistics").fetchall()
    finally:
        conn.row_factory = prev_factory
    return [dict(row) for row in rows]
