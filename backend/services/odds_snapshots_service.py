from __future__ import annotations

import json
import re
import sqlite3
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

MARKET_KEYS_BY_ID: Dict[int, str] = {
    1: "match_1x2",
    5: "ou_2_5",
    8: "btts",
    45: "corners_ou",
    80: "cards_ou",
}

_OU_LINE_PATTERN = re.compile(r"^(over|under)\s+([0-9]+(?:[.,][0-9]+)?)\b", re.IGNORECASE)
_HOME_SELECTION_TOKENS = {"1", "home", "local", "team1"}
_DRAW_SELECTION_TOKENS = {"x", "draw", "tie", "empate"}
_AWAY_SELECTION_TOKENS = {"2", "away", "visitor", "visitante", "team2"}
_YES_TOKENS = {"yes", "y", "si", "sí"}
_NO_TOKENS = {"no", "n"}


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


def _line_equals_2_5(line: Optional[float]) -> bool:
    if line is None:
        return False
    return abs(float(line) - 2.5) < 1e-9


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
                        if selection_key is None or not _line_equals_2_5(line):
                            continue
                        line = 2.5
                    elif market_id == 8:
                        selection_key = _map_yes_no_selection(provider_selection)
                        if selection_key is None:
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
    skipped = 0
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
            key_payload = {
                "fixture_id": row["fixture_id"],
                "market_id": row["market_id"],
                "line": row["line"],
                "selection_key": row["selection_key"],
                "provider_selection": row["provider_selection"],
                "bookmaker_id": row["bookmaker_id"],
                "captured_at_utc": captured_at_utc,
                "source": row["source"],
            }
            existing = conn.execute(
                """
                SELECT id
                FROM odds_snapshots
                WHERE fixture_id = :fixture_id
                  AND market_id = :market_id
                  AND ((line = :line) OR (line IS NULL AND :line IS NULL))
                  AND selection_key = :selection_key
                  AND provider_selection = :provider_selection
                  AND bookmaker_id = :bookmaker_id
                  AND captured_at_utc = :captured_at_utc
                  AND source = :source
                LIMIT 1
                """,
                key_payload,
            ).fetchone()

            payload = {
                **row,
                "captured_at_utc": captured_at_utc,
                "is_closing": 1 if is_closing else 0,
            }
            if existing:
                conn.execute(
                    """
                    UPDATE odds_snapshots
                    SET
                        market_key = :market_key,
                        odds = :odds,
                        raw_json = :raw_json,
                        is_closing = :is_closing,
                        bookmaker_name = :bookmaker_name
                    WHERE id = :row_id
                    """,
                    {
                        "market_key": payload["market_key"],
                        "odds": payload["odds"],
                        "raw_json": payload["raw_json"],
                        "is_closing": payload["is_closing"],
                        "bookmaker_name": payload["bookmaker_name"],
                        "row_id": int(existing[0]),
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
        "skipped": skipped,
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
) -> Dict[str, Any]:
    normalized_id_set: set[int] = set()
    for fixture_id in fixture_ids:
        parsed_fixture_id = _parse_int(fixture_id)
        if parsed_fixture_id is None or parsed_fixture_id <= 0:
            continue
        normalized_id_set.add(parsed_fixture_id)
    normalized_ids = sorted(normalized_id_set)
    requested = len(normalized_ids)

    processed = 0
    inserted = 0
    updated = 0
    skipped = 0
    errors: List[Dict[str, Any]] = []

    for fixture_id in normalized_ids:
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

    return {
        "requested": requested,
        "processed": processed,
        "inserted": inserted,
        "updated": updated,
        "skipped": skipped,
        "errors": errors,
    }
