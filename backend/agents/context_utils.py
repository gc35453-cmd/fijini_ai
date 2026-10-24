# backend/agents/context_utils.py
"""Shared helpers for context providers (Gemini and Merv Local).

Extracted from context_agent.py to avoid circular imports between
context_agent.py (which dispatches to providers) and individual
provider modules (which need these utilities).
"""
from __future__ import annotations

import sqlite3
from typing import Any, Dict

from backend.league_registry import LEAGUES


def clamp(value: float, lo: float, hi: float) -> float:
    """Clamp a value to [lo, hi]."""
    return max(lo, min(hi, value))


def resolve_fixture_metadata(
    conn: sqlite3.Connection,
    fixture_id: int,
) -> Dict[str, Any]:
    """Query fixtures_results for human-readable match metadata.

    Returns a dict with keys: home_team, away_team, league_name, kickoff_utc.
    Falls back to generic values if the fixture is not found.
    """
    prev_factory = conn.row_factory
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute(
            "SELECT home_team, away_team, league_id, kickoff_utc "
            "FROM fixtures_results WHERE fixture_id = ?",
            (fixture_id,),
        ).fetchone()
    finally:
        conn.row_factory = prev_factory

    if row is None:
        return {
            "home_team": "Unknown",
            "away_team": "Unknown",
            "league_name": "Unknown League",
            "kickoff_utc": "Unknown",
        }

    league_id = int(row["league_id"]) if row["league_id"] else 0
    league_cfg = LEAGUES.get(league_id, {})
    league_name = league_cfg.get("name", f"League {league_id}")

    return {
        "home_team": row["home_team"],
        "away_team": row["away_team"],
        "league_name": league_name,
        "kickoff_utc": row["kickoff_utc"],
    }
