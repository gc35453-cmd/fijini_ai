from __future__ import annotations

import asyncio
import os
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Set, Tuple

import requests
from backend.services.unified_data_source import fetch_json as proxy_fetch_json

BASE_URL = "https://v3.football.api-sports.io"
REQUEST_TIMEOUT_SECONDS = 15
TARGET_BETS: Tuple[int, ...] = (5, 8)
ALLOWED_VALUES_BY_BET: Dict[int, Set[str]] = {
    5: {"Over 2.5", "Under 2.5"},
    8: {"Yes", "No"},
}


@dataclass(frozen=True)
class Config:
    api_key: str
    database_path: str
    league_id: int
    season: int
    days_ahead: int
    bookmaker_ids: Set[int]
    snapshot_date: str
    base_url: str = BASE_URL


def utc_today_iso() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def utc_now_iso() -> str:
    return (
        datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def parse_iso_date(value: str) -> str:
    parsed = date.fromisoformat(value)
    return parsed.isoformat()


def parse_int(value: Any) -> Optional[int]:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def parse_float(value: Any) -> Optional[float]:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def parse_csv_ints(value: str) -> Set[int]:
    out: Set[int] = set()
    for token in value.split(","):
        cleaned = token.strip()
        if not cleaned:
            continue
        parsed = parse_int(cleaned)
        if parsed is None:
            raise ValueError(f"Invalid integer in CSV list: {cleaned!r}")
        out.add(parsed)
    if not out:
        raise ValueError("BOOKMAKER_IDS must contain at least one integer id.")
    return out


def resolve_sqlite_path(database_url: str) -> str:
    if not database_url.startswith("sqlite:///"):
        raise ValueError("DATABASE_URL must start with sqlite:///")

    raw_path = database_url.replace("sqlite:///", "", 1)
    if raw_path == ":memory:":
        return raw_path

    if os.path.isabs(raw_path):
        return raw_path

    project_root = Path(__file__).resolve().parent.parent
    return str((project_root / raw_path).resolve())


def load_config_from_env(env: Mapping[str, str] = os.environ) -> Config:
    from backend.config import DATA_SOURCE_MODE
    api_key = env.get("API_FOOTBALL_KEY", "").strip()
    if not api_key:
        if DATA_SOURCE_MODE == "free_tier":
            api_key = "free_tier_fake_key"
        else:
            raise RuntimeError("Missing required env var API_FOOTBALL_KEY")

    database_url = env.get("DATABASE_URL", "").strip()
    if not database_url:
        raise RuntimeError("Missing required env var DATABASE_URL")

    league_id = parse_int(env.get("LEAGUE_ID", "78"))
    season = parse_int(env.get("SEASON", "2025"))
    days_ahead = parse_int(env.get("DAYS_AHEAD", "14"))
    if league_id is None:
        raise RuntimeError("LEAGUE_ID must be an integer")
    if season is None:
        raise RuntimeError("SEASON must be an integer")
    if days_ahead is None or days_ahead < 0:
        raise RuntimeError("DAYS_AHEAD must be a non-negative integer")

    bookmaker_ids = parse_csv_ints(env.get("BOOKMAKER_IDS", "11,4"))

    snapshot_date_raw = env.get("SNAPSHOT_DATE", utc_today_iso()).strip()
    if not snapshot_date_raw:
        snapshot_date_raw = utc_today_iso()
    snapshot_date = parse_iso_date(snapshot_date_raw)

    return Config(
        api_key=api_key,
        database_path=resolve_sqlite_path(database_url),
        league_id=league_id,
        season=season,
        days_ahead=days_ahead,
        bookmaker_ids=bookmaker_ids,
        snapshot_date=snapshot_date,
    )


def create_table_and_indexes(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS odds_prematch (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            snapshot_date TEXT NOT NULL,
            fixture_id INTEGER NOT NULL,
            league_id INTEGER NOT NULL,
            season INTEGER NOT NULL,
            bookmaker_id INTEGER NOT NULL,
            bookmaker_name TEXT NOT NULL,
            bet_id INTEGER NOT NULL,
            bet_name TEXT NOT NULL,
            value TEXT NOT NULL,
            odd REAL NOT NULL,
            fetched_at_utc TEXT NOT NULL,
            UNIQUE(snapshot_date, fixture_id, bookmaker_id, bet_id, value)
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_odds_prematch_fixture_id ON odds_prematch (fixture_id)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_odds_prematch_snapshot_date ON odds_prematch (snapshot_date)"
    )


def fetch_json(
    session: requests.Session,
    base_url: str,
    api_key: str,
    endpoint: str,
    params: Mapping[str, Any],
) -> Dict[str, Any]:
    """Route through the unified data source proxy for DATA_SOURCE_MODE support."""
    return proxy_fetch_json(endpoint, dict(params))


def extract_fixture_ids(fixtures_payload: Mapping[str, Any]) -> List[int]:
    fixture_ids: Set[int] = set()
    for item in fixtures_payload.get("response", []) or []:
        fixture = item.get("fixture") if isinstance(item, dict) else None
        fixture_id = parse_int((fixture or {}).get("id"))
        if fixture_id is not None:
            fixture_ids.add(fixture_id)
    return sorted(fixture_ids)


def _extract_bookmaker_rows_for_bet(
    odds_payload: Mapping[str, Any],
    fallback_fixture_id: int,
    fallback_league_id: int,
    fallback_season: int,
    target_bet_id: int,
    allowed_values: Set[str],
    allowed_bookmakers: Set[int],
) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for root in odds_payload.get("response", []) or []:
        if not isinstance(root, dict):
            continue

        fixture_id = parse_int((root.get("fixture") or {}).get("id")) or fallback_fixture_id
        league_id = parse_int((root.get("league") or {}).get("id")) or fallback_league_id
        season = parse_int((root.get("league") or {}).get("season")) or fallback_season

        for bookmaker in root.get("bookmakers", []) or []:
            if not isinstance(bookmaker, dict):
                continue
            bookmaker_id = parse_int(bookmaker.get("id"))
            if bookmaker_id is None or bookmaker_id not in allowed_bookmakers:
                continue

            bookmaker_name = str(bookmaker.get("name") or "")
            if not bookmaker_name:
                continue

            for bet in bookmaker.get("bets", []) or []:
                if not isinstance(bet, dict):
                    continue
                bet_id = parse_int(bet.get("id"))
                if bet_id != target_bet_id:
                    continue

                bet_name = str(bet.get("name") or "")
                if not bet_name:
                    continue

                for value_entry in bet.get("values", []) or []:
                    if not isinstance(value_entry, dict):
                        continue
                    value = str(value_entry.get("value") or "").strip()
                    if value not in allowed_values:
                        continue
                    odd = parse_float(value_entry.get("odd"))
                    if odd is None:
                        continue

                    rows.append(
                        {
                            "fixture_id": fixture_id,
                            "league_id": league_id,
                            "season": season,
                            "bookmaker_id": bookmaker_id,
                            "bookmaker_name": bookmaker_name,
                            "bet_id": bet_id,
                            "bet_name": bet_name,
                            "value": value,
                            "odd": odd,
                        }
                    )
    return rows


def upsert_odds_row(
    conn: sqlite3.Connection,
    snapshot_date: str,
    fetched_at_utc: str,
    row: Mapping[str, Any],
) -> str:
    key_params = {
        "snapshot_date": snapshot_date,
        "fixture_id": row["fixture_id"],
        "bookmaker_id": row["bookmaker_id"],
        "bet_id": row["bet_id"],
        "value": row["value"],
    }
    existing = conn.execute(
        """
        SELECT 1
        FROM odds_prematch
        WHERE snapshot_date = :snapshot_date
          AND fixture_id = :fixture_id
          AND bookmaker_id = :bookmaker_id
          AND bet_id = :bet_id
          AND value = :value
        LIMIT 1
        """,
        key_params,
    ).fetchone()

    payload = {
        "snapshot_date": snapshot_date,
        "fixture_id": row["fixture_id"],
        "league_id": row["league_id"],
        "season": row["season"],
        "bookmaker_id": row["bookmaker_id"],
        "bookmaker_name": row["bookmaker_name"],
        "bet_id": row["bet_id"],
        "bet_name": row["bet_name"],
        "value": row["value"],
        "odd": row["odd"],
        "fetched_at_utc": fetched_at_utc,
    }
    conn.execute(
        """
        INSERT INTO odds_prematch (
            snapshot_date,
            fixture_id,
            league_id,
            season,
            bookmaker_id,
            bookmaker_name,
            bet_id,
            bet_name,
            value,
            odd,
            fetched_at_utc
        )
        VALUES (
            :snapshot_date,
            :fixture_id,
            :league_id,
            :season,
            :bookmaker_id,
            :bookmaker_name,
            :bet_id,
            :bet_name,
            :value,
            :odd,
            :fetched_at_utc
        )
        ON CONFLICT(snapshot_date, fixture_id, bookmaker_id, bet_id, value)
        DO UPDATE SET
            odd = excluded.odd,
            bookmaker_name = excluded.bookmaker_name,
            bet_name = excluded.bet_name,
            fetched_at_utc = excluded.fetched_at_utc
        """,
        payload,
    )

    if existing:
        return "updated"
    return "inserted"


def iter_target_rows_for_fixture(
    session: requests.Session,
    config: Config,
    fixture_id: int,
) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for bet_id in TARGET_BETS:
        odds_payload = fetch_json(
            session=session,
            base_url=config.base_url,
            api_key=config.api_key,
            endpoint="odds",
            params={"fixture": fixture_id, "bet": bet_id},
        )
        rows.extend(
            _extract_bookmaker_rows_for_bet(
                odds_payload=odds_payload,
                fallback_fixture_id=fixture_id,
                fallback_league_id=config.league_id,
                fallback_season=config.season,
                target_bet_id=bet_id,
                allowed_values=ALLOWED_VALUES_BY_BET[bet_id],
                allowed_bookmakers=config.bookmaker_ids,
            )
        )
    return rows


def ingest(config: Config) -> Dict[str, int | str]:
    start_date = parse_iso_date(config.snapshot_date)
    end_date = (date.fromisoformat(start_date) + timedelta(days=config.days_ahead)).isoformat()

    database_path = config.database_path
    if database_path != ":memory:":
        os.makedirs(os.path.dirname(database_path), exist_ok=True)

    fixtures_processed = 0
    rows_inserted = 0
    rows_updated = 0

    with sqlite3.connect(database_path) as conn:
        create_table_and_indexes(conn)

        with requests.Session() as session:
            fixtures_payload = fetch_json(
                session=session,
                base_url=config.base_url,
                api_key=config.api_key,
                endpoint="fixtures",
                params={
                    "league": config.league_id,
                    "season": config.season,
                    "from": start_date,
                    "to": end_date,
                },
            )
            fixture_ids = extract_fixture_ids(fixtures_payload)

            for fixture_id in fixture_ids:
                try:
                    rows = iter_target_rows_for_fixture(session, config, fixture_id)
                except Exception as exc:  # noqa: BLE001
                    print(f"[ERROR] fixture_id={fixture_id} odds fetch failed: {exc}")
                    continue

                fetched_at_utc = utc_now_iso()
                for row in rows:
                    result = upsert_odds_row(
                        conn=conn,
                        snapshot_date=config.snapshot_date,
                        fetched_at_utc=fetched_at_utc,
                        row=row,
                    )
                    if result == "inserted":
                        rows_inserted += 1
                    else:
                        rows_updated += 1

                fixtures_processed += 1

        conn.commit()

    return {
        "fixtures_processed": fixtures_processed,
        "rows_inserted": rows_inserted,
        "rows_updated": rows_updated,
        "snapshot_date": config.snapshot_date,
    }


def main() -> None:
    import argparse as _ap
    _parser = _ap.ArgumentParser(description="Ingest prematch odds from API-Football.")
    _parser.add_argument("--league-id", type=int, default=None, help="League ID (overrides LEAGUE_ID env var)")
    _parser.add_argument("--snapshot-date", default=None, help="Snapshot date (overrides SNAPSHOT_DATE env var)")
    _args, _ = _parser.parse_known_args()
    if _args.league_id is not None:
        os.environ["LEAGUE_ID"] = str(_args.league_id)
    if _args.snapshot_date is not None:
        os.environ["SNAPSHOT_DATE"] = _args.snapshot_date
    config = load_config_from_env()
    summary = ingest(config)
    print(
        "summary "
        f"fixtures_processed={summary['fixtures_processed']} "
        f"rows_inserted={summary['rows_inserted']} "
        f"rows_updated={summary['rows_updated']} "
        f"snapshot_date={summary['snapshot_date']}"
    )


if __name__ == "__main__":
    main()
