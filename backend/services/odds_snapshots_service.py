from __future__ import annotations

import hashlib
import json
import logging
import re
import sqlite3
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)

API_FOOTBALL_ODDS_FIXTURE_ID_MAX_DIGITS = 10

# Source-priority guardrail (prevention of provider-cutover semantic twins).
#
# Groups define sets of `source` strings that represent the SAME semantic
# observation under different provider namespaces. Within a group, only the
# highest-priority source should persist for a given
# (fixture_id, market_id, line, selection_key, bookmaker_id) key. A lower-
# priority row is skipped at insert time and reported in the result dict
# under "source_priority_skipped".
#
# Pairs OUTSIDE any group are treated as independent observations (e.g.
# pinnacle_fdc + pinnacle_fdc_close, or betfair_exchange vs api_football).
#
# Adding a new group is the explicit, reviewed action required to extend
# this guardrail to a future cutover.
_MUTUALLY_EXCLUSIVE_SOURCE_GROUPS: Tuple[Tuple[str, ...], ...] = (
    # api_football is authoritative post-cutover; free_tier is legacy.
    ("api_football", "free_tier"),
)


def _higher_priority_sources_for(source: str) -> Tuple[str, ...]:
    for group in _MUTUALLY_EXCLUSIVE_SOURCE_GROUPS:
        if source in group:
            idx = group.index(source)
            return group[:idx]
    return ()


def _lower_priority_sources_for(source: str) -> Tuple[str, ...]:
    """Symmetric counterpart: return sources of strictly lower priority.

    Used when a higher-priority row is entering and any pre-existing
    semantic twin under a lower-priority source must be evicted in the
    same transaction — otherwise the cutover leak reappears whenever
    ingest order is reversed (legacy row already present, authoritative
    row arrives afterwards).
    """
    for group in _MUTUALLY_EXCLUSIVE_SOURCE_GROUPS:
        if source in group:
            idx = group.index(source)
            return group[idx + 1 :]
    return ()

MARKET_KEYS_BY_ID: Dict[int, str] = {
    1: "match_1x2",
    5: "ou_2_5",
    8: "btts",
    10: "double_chance",
    31: "asian_handicap",
    45: "corners_ou",
    80: "cards_ou",
}

def compute_odds_hash(odds: float) -> str:
    """SHA-256[:16] of the decimal odds value.

    Used to detect line movement — if the hash matches the stored value,
    the odds haven't changed and the row can be skipped or just refreshed.
    """
    return hashlib.sha256(f"{odds:.4f}".encode()).hexdigest()[:16]


_OU_LINE_PATTERN = re.compile(r"^(over|under)\s+([0-9]+(?:[.,][0-9]+)?)\b", re.IGNORECASE)
_HOME_SELECTION_TOKENS = {"1", "home", "local", "team1"}
_DRAW_SELECTION_TOKENS = {"x", "draw", "tie", "empate"}
_AWAY_SELECTION_TOKENS = {"2", "away", "visitor", "visitante", "team2"}
_YES_TOKENS = {"yes", "y", "si", "sí"}
_NO_TOKENS = {"no", "n"}

# Double Chance selection mapping (API-Football: "Home/Draw", "Home/Away", "Draw/Away")
_DOUBLE_CHANCE_MAP = {
    "home/draw": "home_draw",
    "1x": "home_draw",
    "home or draw": "home_draw",
    "home/away": "home_away",
    "12": "home_away",
    "home or away": "home_away",
    "draw/away": "draw_away",
    "x2": "draw_away",
    "draw or away": "draw_away",
}

# Asian Handicap selection parsing
_AH_LINE_PATTERN = re.compile(
    r"^(home|away|1|2)\s+([+-]?[0-9]+(?:[.,][0-9]+)?)\b",
    re.IGNORECASE,
)


def _fixture_id_digit_count(fixture_id: int) -> int:
    return len(str(abs(int(fixture_id))))


def _build_incompatible_fixture_error(fixture_id: int, max_fixture_id_digits: int) -> Dict[str, Any]:
    digit_count = _fixture_id_digit_count(fixture_id)
    return {
        "fixture_id": int(fixture_id),
        "error": {
            "reason": "incompatible_fixture_id",
            "detail": (
                f"fixture_id has {digit_count} digits; provider odds lookup "
                f"supports at most {int(max_fixture_id_digits)} digits."
            ),
            "source": "local_validation",
            "constraint": f"fixture_id_digits <= {int(max_fixture_id_digits)}",
            "fixture_id_digits": int(digit_count),
            "max_fixture_id_digits": int(max_fixture_id_digits),
        },
    }


def _summarize_sync_errors(errors: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    incompatible_fixture_ids: List[int] = []
    remote_error_fixture_ids: List[int] = []
    local_error_fixture_ids: List[int] = []

    for entry in errors:
        try:
            fixture_id = int(entry.get("fixture_id"))  # type: ignore[arg-type]
        except (TypeError, ValueError, AttributeError):
            continue
        raw_error = entry.get("error") if isinstance(entry, Mapping) else None
        if not isinstance(raw_error, Mapping):
            local_error_fixture_ids.append(fixture_id)
            continue
        reason = str(raw_error.get("reason") or "").strip().lower()
        source = str(raw_error.get("source") or "").strip().lower()
        if reason == "incompatible_fixture_id" or source == "local_validation":
            incompatible_fixture_ids.append(fixture_id)
        elif reason in {"fetch_exception", "persist_exception"}:
            local_error_fixture_ids.append(fixture_id)
        else:
            remote_error_fixture_ids.append(fixture_id)

    incompatible_fixture_ids = sorted(set(incompatible_fixture_ids))
    remote_error_fixture_ids = sorted(set(remote_error_fixture_ids))
    local_error_fixture_ids = sorted(set(local_error_fixture_ids))
    return {
        "error_count": len(errors),
        "incompatible_fixture_ids_count": len(incompatible_fixture_ids),
        "incompatible_fixture_ids": incompatible_fixture_ids,
        "remote_error_count": len(remote_error_fixture_ids),
        "remote_error_fixture_ids": remote_error_fixture_ids,
        "local_error_count": len(local_error_fixture_ids),
        "local_error_fixture_ids": local_error_fixture_ids,
    }


_NEW_TABLE_DDL = """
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
    odds_hash TEXT,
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
        source
    )
)
"""


def _needs_migration(conn: sqlite3.Connection) -> bool:
    """Check if the old schema (captured_at_utc in UNIQUE) is in use."""
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='odds_snapshots'"
    ).fetchone()
    if not row:
        return False  # Table doesn't exist yet — will be created fresh.

    # Check if 'odds_hash' column exists — if not, the old schema is in use.
    cols = {
        info[1]
        for info in conn.execute("PRAGMA table_info(odds_snapshots)").fetchall()
    }
    return "odds_hash" not in cols


def _migrate_schema(conn: sqlite3.Connection) -> None:
    """Migrate from old schema (captured_at_utc in UNIQUE) to new schema."""
    logger.info("odds_snapshots: migrating schema — removing captured_at_utc from UNIQUE, adding odds_hash")
    conn.execute(
        """
        CREATE TABLE odds_snapshots_new (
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
            odds_hash TEXT,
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
                source
            )
        )
        """
    )
    # Deduplicate: keep the row with MAX(captured_at_utc) per unique key.
    conn.execute(
        """
        INSERT INTO odds_snapshots_new (
            fixture_id, market_id, market_key, line, selection_key,
            provider_selection, bookmaker_id, bookmaker_name, odds,
            captured_at_utc, is_closing, source, raw_json
        )
        SELECT fixture_id, market_id, market_key, line, selection_key,
               provider_selection, bookmaker_id, bookmaker_name, odds,
               captured_at_utc, is_closing, source, raw_json
        FROM (
            SELECT *, ROW_NUMBER() OVER (
                PARTITION BY fixture_id, market_id, line, selection_key,
                             provider_selection, bookmaker_id, source
                ORDER BY captured_at_utc DESC, id DESC
            ) AS rn
            FROM odds_snapshots
        )
        WHERE rn = 1
        """
    )
    conn.execute("DROP TABLE odds_snapshots")
    conn.execute("ALTER TABLE odds_snapshots_new RENAME TO odds_snapshots")

    # Backfill odds_hash for migrated rows.
    rows = conn.execute("SELECT id, odds FROM odds_snapshots WHERE odds_hash IS NULL").fetchall()
    for row_id, odds in rows:
        conn.execute(
            "UPDATE odds_snapshots SET odds_hash = ? WHERE id = ?",
            (compute_odds_hash(float(odds)), row_id),
        )
    logger.info("odds_snapshots: migration complete — %d rows migrated, odds_hash backfilled", len(rows))


def ensure_odds_snapshots_schema(conn: sqlite3.Connection) -> None:
    # One-time cleanup: drop orphaned odds_prematch table.
    conn.execute("DROP TABLE IF EXISTS odds_prematch")

    if _needs_migration(conn):
        _migrate_schema(conn)
    else:
        conn.execute(_NEW_TABLE_DDL)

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
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_odds_snapshots_clv_lookup
        ON odds_snapshots (fixture_id, market_id, selection_key, bookmaker_id, captured_at_utc DESC, id DESC)
        """
    )


def canonicalize_provider_selection(value: str) -> str:
    return " ".join(str(value or "").split())


def _normalize_text(value: Optional[str]) -> str:
    if value is None:
        return ""
    return " ".join(str(value).strip().lower().split())


def _parse_int(value: Any) -> Optional[int]:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _normalize_int_id_set(values: Optional[Sequence[int]]) -> Optional[set[int]]:
    if values is None:
        return None

    out: set[int] = set()
    for raw in values:
        parsed = _parse_int(raw)
        if parsed is None or parsed <= 0:
            continue
        out.add(parsed)
    return out


def _parse_float(value: Any) -> Optional[float]:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    if parsed <= 0:
        return None
    return parsed


def _parse_over_under_line(provider_selection: str) -> Tuple[Optional[str], Optional[float]]:
    match = _OU_LINE_PATTERN.match(provider_selection)
    if not match:
        return None, None
    selection_key = "over" if str(match.group(1)).strip().lower() == "over" else "under"
    line_text = str(match.group(2)).replace(",", ".")
    try:
        line = float(line_text)
    except (TypeError, ValueError):
        return None, None
    return selection_key, line


def _map_yes_no_selection(provider_selection: str) -> Optional[str]:
    normalized = _normalize_text(provider_selection)
    if not normalized:
        return None
    token = normalized.split(" ", 1)[0]
    if token in _YES_TOKENS:
        return "yes"
    if token in _NO_TOKENS:
        return "no"
    return None


def _map_1x2_selection(
    provider_selection: str,
    home_team: Optional[str],
    away_team: Optional[str],
) -> str:
    normalized = _normalize_text(provider_selection)
    if normalized in _HOME_SELECTION_TOKENS:
        return "home"
    if normalized in _DRAW_SELECTION_TOKENS:
        return "draw"
    if normalized in _AWAY_SELECTION_TOKENS:
        return "away"

    normalized_home = _normalize_text(home_team)
    normalized_away = _normalize_text(away_team)
    if normalized and normalized_home and normalized == normalized_home:
        return "home"
    if normalized and normalized_away and normalized == normalized_away:
        return "away"
    return "unmapped"


_GOALS_OU_LINES = {1.5, 2.5, 3.5}


def _is_accepted_goals_line(line: Optional[float]) -> bool:
    if line is None:
        return False
    return any(abs(float(line) - target) < 1e-9 for target in _GOALS_OU_LINES)


def _line_equals_2_5(line: Optional[float]) -> bool:
    if line is None:
        return False
    return abs(float(line) - 2.5) < 1e-9


def _map_double_chance_selection(provider_selection: str) -> Optional[str]:
    normalized = _normalize_text(provider_selection)
    if not normalized:
        return None
    return _DOUBLE_CHANCE_MAP.get(normalized)


def _map_asian_handicap_selection(
    provider_selection: str,
    home_team: Optional[str],
    away_team: Optional[str],
) -> Tuple[Optional[str], Optional[float]]:
    """Parse Asian Handicap selection like 'Home -1.5' or 'Away +0.5'."""
    match = _AH_LINE_PATTERN.match(provider_selection.strip())
    if match:
        side_raw = match.group(1).strip().lower()
        line_text = match.group(2).replace(",", ".")
        try:
            line = float(line_text)
        except (TypeError, ValueError):
            return None, None
        if side_raw in ("home", "1"):
            return "home_cover", line
        if side_raw in ("away", "2"):
            return "away_cover", line
        return None, None

    # Fallback: try matching team names
    normalized = _normalize_text(provider_selection)
    if not normalized:
        return None, None
    # Try to extract a numeric handicap from the end
    parts = normalized.rsplit(" ", 1)
    if len(parts) == 2:
        team_part, line_part = parts
        try:
            line = float(line_part.replace(",", "."))
        except (TypeError, ValueError):
            return None, None
        normalized_home = _normalize_text(home_team)
        normalized_away = _normalize_text(away_team)
        if normalized_home and team_part == normalized_home:
            return "home_cover", line
        if normalized_away and team_part == normalized_away:
            return "away_cover", line
    return None, None


def _line_sort_value(line: Optional[float]) -> Tuple[int, float]:
    if line is None:
        return (0, 0.0)
    return (1, float(line))


def _row_identity(row: Mapping[str, Any]) -> Tuple[Any, ...]:
    return (
        int(row["fixture_id"]),
        int(row["market_id"]),
        row.get("line"),
        str(row["selection_key"]),
        str(row["provider_selection"]),
        int(row["bookmaker_id"]),
        str(row["source"]),
    )


def _row_sort_key(row: Mapping[str, Any]) -> Tuple[Any, ...]:
    return (
        int(row["fixture_id"]),
        int(row["market_id"]),
        _line_sort_value(row.get("line")),
        str(row["selection_key"]),
        str(row["provider_selection"]),
        int(row["bookmaker_id"]),
        str(row["source"]),
        str(row.get("bookmaker_name") or ""),
        float(row["odds"]),
        str(row["raw_json"]),
    )


def _stable_dedupe_rows(rows: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    deduped: Dict[Tuple[Any, ...], Dict[str, Any]] = {}
    for row in sorted(rows, key=_row_sort_key):
        deduped[_row_identity(row)] = dict(row)
    return list(sorted(deduped.values(), key=_row_sort_key))


def normalize_odds_payload(
    *,
    fixture_id: int,
    payload: Mapping[str, Any],
    source: str,
    home_team: Optional[str] = None,
    away_team: Optional[str] = None,
    allowed_bookmaker_ids: Optional[Sequence[int]] = None,
    allowed_market_ids: Optional[Sequence[int]] = None,
) -> List[Dict[str, Any]]:
    normalized_rows: List[Dict[str, Any]] = []
    allowed_bookmaker_id_set = _normalize_int_id_set(allowed_bookmaker_ids)
    if allowed_bookmaker_id_set is not None and not allowed_bookmaker_id_set:
        return normalized_rows
    allowed_market_id_set = _normalize_int_id_set(allowed_market_ids)
    if allowed_market_id_set is not None and not allowed_market_id_set:
        return normalized_rows
    response_items = payload.get("response", []) if isinstance(payload, Mapping) else []
    if not isinstance(response_items, list):
        return normalized_rows

    for item in response_items:
        if not isinstance(item, dict):
            continue

        parsed_fixture_id = _parse_int((item.get("fixture") or {}).get("id")) if isinstance(item.get("fixture"), dict) else None
        fixture_id_used = parsed_fixture_id or int(fixture_id)
        bookmakers = item.get("bookmakers", [])
        if not isinstance(bookmakers, list):
            continue

        for bookmaker in bookmakers:
            if not isinstance(bookmaker, dict):
                continue
            bookmaker_id = _parse_int(bookmaker.get("id"))
            if bookmaker_id is None:
                continue
            if allowed_bookmaker_id_set is not None and bookmaker_id not in allowed_bookmaker_id_set:
                continue
            bookmaker_name_raw = str(bookmaker.get("name") or "").strip()
            bookmaker_name = bookmaker_name_raw or None

            bets = bookmaker.get("bets", [])
            if not isinstance(bets, list):
                continue

            for bet in bets:
                if not isinstance(bet, dict):
                    continue
                market_id = _parse_int(bet.get("id"))
                if market_id is None:
                    continue
                if allowed_market_id_set is not None and market_id not in allowed_market_id_set:
                    continue
                if market_id not in MARKET_KEYS_BY_ID:
                    continue
                market_key = MARKET_KEYS_BY_ID[market_id]
                bet_name = str(bet.get("name") or "")
                values = bet.get("values", [])
                if not isinstance(values, list):
                    continue

                for value_entry in values:
                    if not isinstance(value_entry, dict):
                        continue
                    provider_selection = canonicalize_provider_selection(str(value_entry.get("value") or ""))
                    if not provider_selection:
                        continue
                    odds = _parse_float(value_entry.get("odd"))
                    if odds is None:
                        continue

                    selection_key: Optional[str] = None
                    line: Optional[float] = None

                    if market_id == 1:
                        selection_key = _map_1x2_selection(
                            provider_selection=provider_selection,
                            home_team=home_team,
                            away_team=away_team,
                        )
                    elif market_id == 5:
                        selection_key, line = _parse_over_under_line(provider_selection)
                        if selection_key is None or not _is_accepted_goals_line(line):
                            continue
                    elif market_id == 8:
                        selection_key = _map_yes_no_selection(provider_selection)
                        if selection_key is None:
                            continue
                    elif market_id == 10:
                        selection_key = _map_double_chance_selection(provider_selection)
                        if selection_key is None:
                            continue
                    elif market_id == 31:
                        selection_key, line = _map_asian_handicap_selection(
                            provider_selection, home_team, away_team,
                        )
                        if selection_key is None or line is None:
                            continue
                    elif market_id in (45, 80):
                        selection_key, line = _parse_over_under_line(provider_selection)
                        if selection_key is None or line is None:
                            continue
                    else:
                        continue

                    raw_json = json.dumps(
                        {
                            "bet": {
                                "id": market_id,
                                "name": bet_name,
                            },
                            "bookmaker": {
                                "id": bookmaker_id,
                                "name": bookmaker_name,
                            },
                            "fixture_id": fixture_id_used,
                            "value": value_entry,
                        },
                        ensure_ascii=True,
                        separators=(",", ":"),
                        sort_keys=True,
                    )

                    normalized_rows.append(
                        {
                            "fixture_id": fixture_id_used,
                            "market_id": market_id,
                            "market_key": market_key,
                            "line": line,
                            "selection_key": str(selection_key),
                            "provider_selection": provider_selection,
                            "bookmaker_id": bookmaker_id,
                            "bookmaker_name": bookmaker_name,
                            "odds": float(odds),
                            "source": str(source),
                            "raw_json": raw_json,
                        }
                    )

    return _stable_dedupe_rows(normalized_rows)


def persist_odds_snapshots(
    *,
    conn: sqlite3.Connection,
    rows: Sequence[Mapping[str, Any]],
    captured_at_utc: str,
    is_closing: bool,
) -> Dict[str, int]:
    """Persist odds snapshot rows using SAVEPOINTs for internal atomicity.

    IMPORTANT: This function does NOT commit the transaction.
    Callers MUST call ``conn.commit()`` after this function returns
    to make the changes durable.
    """
    ensure_odds_snapshots_schema(conn)
    savepoint_name = "odds_snapshots_persist"
    inserted = 0
    updated = 0
    refreshed = 0
    skipped = 0
    source_priority_skipped = 0
    source_priority_evicted = 0
    prepared_rows: List[Dict[str, Any]] = []

    for row in rows:
        try:
            fixture_id = int(row["fixture_id"])
            market_id = int(row["market_id"])
            market_key = str(row["market_key"])
            selection_key = str(row["selection_key"])
            bookmaker_id = int(row["bookmaker_id"])
            source = str(row["source"])
            odds = float(row["odds"])
            raw_json = str(row["raw_json"])
        except (KeyError, TypeError, ValueError):
            skipped += 1
            continue

        provider_selection = canonicalize_provider_selection(str(row.get("provider_selection") or ""))
        if not provider_selection:
            skipped += 1
            continue

        line_raw = row.get("line")
        line: Optional[float] = None
        if line_raw is not None:
            try:
                line = float(line_raw)
            except (TypeError, ValueError):
                skipped += 1
                continue

        bookmaker_name_raw = str(row.get("bookmaker_name") or "").strip()
        bookmaker_name = bookmaker_name_raw or None

        prepared_rows.append(
            {
                "fixture_id": fixture_id,
                "market_id": market_id,
                "market_key": market_key,
                "line": line,
                "selection_key": selection_key,
                "provider_selection": provider_selection,
                "bookmaker_id": bookmaker_id,
                "bookmaker_name": bookmaker_name,
                "odds": odds,
                "source": source,
                "raw_json": raw_json,
            }
        )

    deduped_rows = _stable_dedupe_rows(prepared_rows)
    if not deduped_rows:
        return {
            "inserted": 0,
            "updated": 0,
            "refreshed": 0,
            "skipped": skipped,
            "total": 0,
        }

    conn.execute(f"SAVEPOINT {savepoint_name}")
    try:
        if is_closing:
            for row in deduped_rows:
                conn.execute(
                    """
                    UPDATE odds_snapshots
                    SET is_closing = 0
                    WHERE fixture_id = :fixture_id
                      AND market_id = :market_id
                      AND ((line = :line) OR (line IS NULL AND :line IS NULL))
                      AND selection_key = :selection_key
                      AND bookmaker_id = :bookmaker_id
                      AND source = :source
                      AND is_closing = 1
                    """,
                    row,
                )

        for row in deduped_rows:
            # Source-priority guardrail: if an equivalent semantic observation
            # already exists under a higher-priority source within the same
            # mutually-exclusive group, skip this row. Prevents reintroducing
            # free_tier + api_football semantic twins (the 2026-04 cutover
            # leak). Uses NULL-safe line match to mirror the cleanup key.
            higher_sources = _higher_priority_sources_for(row["source"])
            if higher_sources:
                placeholders = ",".join("?" * len(higher_sources))
                conflict = conn.execute(
                    f"""
                    SELECT 1 FROM odds_snapshots
                    WHERE fixture_id = ?
                      AND market_id = ?
                      AND ((line IS NULL AND ? IS NULL) OR line = ?)
                      AND selection_key = ?
                      AND bookmaker_id = ?
                      AND source IN ({placeholders})
                    LIMIT 1
                    """,
                    (
                        row["fixture_id"],
                        row["market_id"],
                        row["line"],
                        row["line"],
                        row["selection_key"],
                        row["bookmaker_id"],
                        *higher_sources,
                    ),
                ).fetchone()
                if conflict:
                    source_priority_skipped += 1
                    logger.warning(
                        "odds_snapshots.source_priority_skip "
                        "fixture_id=%s market_id=%s line=%s selection_key=%s "
                        "bookmaker_id=%s skipped_source=%s higher=%s",
                        row["fixture_id"],
                        row["market_id"],
                        row["line"],
                        row["selection_key"],
                        row["bookmaker_id"],
                        row["source"],
                        higher_sources,
                    )
                    continue

            # Symmetric side: if this row is the higher-priority source, evict
            # any pre-existing twin under a lower-priority source in the same
            # transaction before inserting. Covers the reversed-order path
            # (free_tier ingested first, api_football arrives afterwards).
            lower_sources = _lower_priority_sources_for(row["source"])
            if lower_sources:
                lp_placeholders = ",".join("?" * len(lower_sources))
                evict_cursor = conn.execute(
                    f"""
                    DELETE FROM odds_snapshots
                    WHERE fixture_id = ?
                      AND market_id = ?
                      AND ((line IS NULL AND ? IS NULL) OR line = ?)
                      AND selection_key = ?
                      AND bookmaker_id = ?
                      AND source IN ({lp_placeholders})
                    """,
                    (
                        row["fixture_id"],
                        row["market_id"],
                        row["line"],
                        row["line"],
                        row["selection_key"],
                        row["bookmaker_id"],
                        *lower_sources,
                    ),
                )
                evicted_rows = int(evict_cursor.rowcount or 0)
                if evicted_rows:
                    source_priority_evicted += evicted_rows
                    logger.warning(
                        "odds_snapshots.source_priority_evict "
                        "fixture_id=%s market_id=%s line=%s selection_key=%s "
                        "bookmaker_id=%s incoming_source=%s evicted_sources=%s "
                        "evicted_rows=%s",
                        row["fixture_id"],
                        row["market_id"],
                        row["line"],
                        row["selection_key"],
                        row["bookmaker_id"],
                        row["source"],
                        lower_sources,
                        evicted_rows,
                    )

            new_hash = compute_odds_hash(row["odds"])
            key_payload = {
                "fixture_id": row["fixture_id"],
                "market_id": row["market_id"],
                "line": row["line"],
                "selection_key": row["selection_key"],
                "provider_selection": row["provider_selection"],
                "bookmaker_id": row["bookmaker_id"],
                "source": row["source"],
            }
            existing = conn.execute(
                """
                SELECT id, odds_hash
                FROM odds_snapshots
                WHERE fixture_id = :fixture_id
                  AND market_id = :market_id
                  AND ((line = :line) OR (line IS NULL AND :line IS NULL))
                  AND selection_key = :selection_key
                  AND provider_selection = :provider_selection
                  AND bookmaker_id = :bookmaker_id
                  AND source = :source
                LIMIT 1
                """,
                key_payload,
            ).fetchone()

            payload = {
                **row,
                "odds_hash": new_hash,
                "captured_at_utc": captured_at_utc,
                "is_closing": 1 if is_closing else 0,
            }
            if existing:
                existing_id, existing_hash = int(existing[0]), existing[1]
                if existing_hash == new_hash:
                    # Same odds — just refresh the timestamp.
                    conn.execute(
                        """
                        UPDATE odds_snapshots
                        SET captured_at_utc = :captured_at_utc,
                            is_closing = :is_closing
                        WHERE id = :row_id
                        """,
                        {
                            "captured_at_utc": captured_at_utc,
                            "is_closing": payload["is_closing"],
                            "row_id": existing_id,
                        },
                    )
                    refreshed += 1
                else:
                    # Line movement — full update.
                    conn.execute(
                        """
                        UPDATE odds_snapshots
                        SET
                            market_key = :market_key,
                            odds = :odds,
                            odds_hash = :odds_hash,
                            raw_json = :raw_json,
                            captured_at_utc = :captured_at_utc,
                            is_closing = :is_closing,
                            bookmaker_name = :bookmaker_name
                        WHERE id = :row_id
                        """,
                        {
                            "market_key": payload["market_key"],
                            "odds": payload["odds"],
                            "odds_hash": new_hash,
                            "raw_json": payload["raw_json"],
                            "captured_at_utc": captured_at_utc,
                            "is_closing": payload["is_closing"],
                            "bookmaker_name": payload["bookmaker_name"],
                            "row_id": existing_id,
                        },
                    )
                    updated += 1
            else:
                conn.execute(
                    """
                    INSERT INTO odds_snapshots (
                        fixture_id,
                        market_id,
                        market_key,
                        line,
                        selection_key,
                        provider_selection,
                        bookmaker_id,
                        bookmaker_name,
                        odds,
                        odds_hash,
                        captured_at_utc,
                        is_closing,
                        source,
                        raw_json
                    )
                    VALUES (
                        :fixture_id,
                        :market_id,
                        :market_key,
                        :line,
                        :selection_key,
                        :provider_selection,
                        :bookmaker_id,
                        :bookmaker_name,
                        :odds,
                        :odds_hash,
                        :captured_at_utc,
                        :is_closing,
                        :source,
                        :raw_json
                    )
                    """,
                    payload,
                )
                inserted += 1

        conn.execute(f"RELEASE SAVEPOINT {savepoint_name}")
    except Exception:
        conn.execute(f"ROLLBACK TO SAVEPOINT {savepoint_name}")
        conn.execute(f"RELEASE SAVEPOINT {savepoint_name}")
        raise

    return {
        "inserted": inserted,
        "updated": updated,
        "refreshed": refreshed,
        "skipped": skipped,
        "source_priority_skipped": source_priority_skipped,
        "source_priority_evicted": source_priority_evicted,
        "total": len(deduped_rows),
    }


def sync_odds_for_fixture_ids(
    *,
    conn: sqlite3.Connection,
    fixture_ids: Sequence[int],
    fetch_fixture_odds: Callable[[int], Mapping[str, Any]],
    source: str,
    captured_at_utc: str,
    is_closing: bool,
    fixture_teams_by_id: Mapping[int, Tuple[Optional[str], Optional[str]]],
    allowed_bookmaker_ids: Optional[Sequence[int]] = None,
    # NOTE: This function delegates to persist_odds_snapshots() which does NOT
    # commit.  Callers MUST call ``conn.commit()`` after this function returns.
    allowed_market_ids: Optional[Sequence[int]] = None,
    max_fixture_id_digits: Optional[int] = None,
) -> Dict[str, Any]:
    normalized_id_set: set[int] = set()
    for fixture_id in fixture_ids:
        parsed_fixture_id = _parse_int(fixture_id)
        if parsed_fixture_id is None or parsed_fixture_id <= 0:
            continue
        normalized_id_set.add(parsed_fixture_id)
    normalized_ids = sorted(normalized_id_set)
    requested = len(normalized_ids)
    eligible_ids: List[int] = []

    processed = 0
    inserted = 0
    updated = 0
    skipped = 0
    errors: List[Dict[str, Any]] = []

    for fixture_id in normalized_ids:
        if max_fixture_id_digits is not None and _fixture_id_digit_count(fixture_id) > int(max_fixture_id_digits):
            errors.append(_build_incompatible_fixture_error(fixture_id, int(max_fixture_id_digits)))
            continue
        eligible_ids.append(fixture_id)

    for fixture_id in eligible_ids:
        home_team, away_team = fixture_teams_by_id.get(fixture_id, (None, None))
        try:
            fetch_output = fetch_fixture_odds(fixture_id)
        except Exception as exc:  # noqa: BLE001
            errors.append(
                {
                    "fixture_id": fixture_id,
                    "error": {
                        "reason": "fetch_exception",
                        "detail": str(exc),
                    },
                }
            )
            continue

        payload: Mapping[str, Any]
        api_error: Optional[Mapping[str, Any]] = None
        if isinstance(fetch_output, Mapping):
            raw_api_error = fetch_output.get("api_error")
            if isinstance(raw_api_error, Mapping) and raw_api_error:
                api_error = raw_api_error
            payload_candidate = fetch_output.get("payload")
            if isinstance(payload_candidate, Mapping):
                payload = payload_candidate
            elif "response" in fetch_output:
                payload = fetch_output
            else:
                payload = {"response": []}
        else:
            payload = {"response": []}

        if api_error is not None:
            errors.append({"fixture_id": fixture_id, "error": dict(api_error)})
            continue

        try:
            rows = normalize_odds_payload(
                fixture_id=fixture_id,
                payload=payload,
                source=source,
                home_team=home_team,
                away_team=away_team,
                allowed_bookmaker_ids=allowed_bookmaker_ids,
                allowed_market_ids=allowed_market_ids,
            )
            out = persist_odds_snapshots(
                conn=conn,
                rows=rows,
                captured_at_utc=captured_at_utc,
                is_closing=is_closing,
            )
        except Exception as exc:  # noqa: BLE001
            errors.append(
                {
                    "fixture_id": fixture_id,
                    "error": {
                        "reason": "persist_exception",
                        "detail": str(exc),
                    },
                }
            )
            continue

        processed += 1
        inserted += int(out.get("inserted", 0))
        updated += int(out.get("updated", 0))
        skipped += int(out.get("skipped", 0))

    summary = _summarize_sync_errors(errors)
    if max_fixture_id_digits is not None:
        summary["provider_fixture_id_constraint"] = f"fixture_id_digits <= {int(max_fixture_id_digits)}"

    return {
        "requested": requested,
        "eligible": len(eligible_ids),
        "processed": processed,
        "inserted": inserted,
        "updated": updated,
        "skipped": skipped,
        "errors": errors,
        **summary,
    }
