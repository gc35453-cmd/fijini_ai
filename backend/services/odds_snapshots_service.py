from __future__ import annotations

import sqlite3


def ensure_odds_snapshots_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS odds_snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            fixture_id INTEGER NOT NULL,
            market_id INTEGER NOT NULL,
            market_key TEXT NOT NULL,
            line REAL,
            selection_key TEXT NOT NULL,
            provider_selection TEXT NOT NULL,
            bookmaker_id INTEGER NOT NULL,
            bookmaker_name TEXT,
            odds REAL NOT NULL,
            captured_at_utc TEXT NOT NULL,
            is_closing INTEGER NOT NULL DEFAULT 0 CHECK(is_closing IN (0, 1)),
            source TEXT NOT NULL,
            raw_json TEXT NOT NULL,
            UNIQUE(
                fixture_id,
                market_id,
                line,
                selection_key,
                provider_selection,
                bookmaker_id,
                captured_at_utc,
                source
            )
        )
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_odds_snapshots_fixture_id
        ON odds_snapshots (fixture_id)
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_odds_snapshots_market_lookup
        ON odds_snapshots (fixture_id, market_id, captured_at_utc)
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_odds_snapshots_closing_lookup
        ON odds_snapshots (
            fixture_id,
            market_id,
            line,
            selection_key,
            bookmaker_id,
            source,
            is_closing
        )
        """
    )
