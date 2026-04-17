from __future__ import annotations

import argparse
import os
import sqlite3
import sys
import time
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Sequence

from backend.ml.b2.time_utils import normalize_iso_kickoff_to_utc_z
from backend.services import api_football_service
from backend.services.sqlite_path import normalize_sqlite_path


SYNTHETIC_FIXTURE_ID_THRESHOLD = 9_000_000_000_000


class BackfillError(RuntimeError):
    pass


@dataclass(frozen=True)
class BackfillConfig:
    league_id: int
    seasons: List[int]
    db_path: str
    from_date: Optional[str]
    to_date: Optional[str]
    batch_size: int
    sleep_ms: int
    max_pages: Optional[int]
    max_fixtures: Optional[int]


@dataclass(frozen=True)
class NormalizedFixtureRow:
    fixture_id: int
    league_id: int
    season: int
    kickoff_utc: str
    status: str
    home_team: str
    away_team: str
    goals_home: int
    goals_away: int
    season_order_index: int
    page_number: int
    item_index: int


@dataclass
class BackfillStats:
    fetched: int = 0
    inserted: int = 0
    updated: int = 0
    skipped_non_ft: int = 0
    skipped_missing_goals: int = 0
    skipped_unparsable_kickoff: int = 0
    skipped_synthetic_fixture_id: int = 0


def _synthetic_ids_allowed() -> bool:
    """Mirror of scripts/ingest_fixtures_results._synthetic_ids_allowed."""
    try:
        from backend.config import DATA_SOURCE_MODE as _mode
        mode = str(_mode).strip().lower()
    except Exception:  # noqa: BLE001
        mode = os.environ.get("DATA_SOURCE_MODE", "api_football").strip().lower()
    if mode == "free_tier":
        return True
    return os.environ.get("ALLOW_SYNTHETIC_FIXTURE_IDS", "").strip() in ("1", "true", "TRUE")


def _chunked(values: Sequence[Any], size: int) -> Iterable[Sequence[Any]]:
    for i in range(0, len(values), size):
        yield values[i:i + size]


def _parse_int(value: Any) -> Optional[int]:
    if isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _positive_int(value: str, *, field_name: str) -> int:
    parsed = _parse_int(value)
    if parsed is None or parsed <= 0:
        raise BackfillError(f"backfill_error invalid_{field_name}={value}")
    return int(parsed)


def _non_negative_int(value: str, *, field_name: str) -> int:
    parsed = _parse_int(value)
    if parsed is None or parsed < 0:
        raise BackfillError(f"backfill_error invalid_{field_name}={value}")
    return int(parsed)


def _validate_iso_date(value: Optional[str], *, field_name: str) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError as exc:
        raise BackfillError(f"backfill_error invalid_{field_name}={value}") from exc


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Backfill FT fixture results into fixtures_results deterministically.",
    )
    parser.add_argument("--league-id", required=True)
    parser.add_argument("--season", action="append", required=True)
    parser.add_argument("--db-path", required=True)
    parser.add_argument("--from-date", default=None)
    parser.add_argument("--to-date", default=None)
    parser.add_argument("--batch-size", default="50")
    parser.add_argument("--sleep-ms", default="0")
    parser.add_argument("--max-pages", default=None)
    parser.add_argument("--max-fixtures", default=None)
    return parser


def _parse_config(argv: Optional[Sequence[str]] = None) -> BackfillConfig:
    parser = _build_arg_parser()
    args = parser.parse_args(argv)

    league_id = _positive_int(str(args.league_id), field_name="league_id")
    seasons_raw = [str(item) for item in list(args.season or [])]
    if not seasons_raw:
        raise BackfillError("backfill_error missing_season")
    seasons = sorted({_positive_int(item, field_name="season") for item in seasons_raw})

    db_path = normalize_sqlite_path(str(args.db_path))
    from_date = _validate_iso_date(args.from_date, field_name="from_date")
    to_date = _validate_iso_date(args.to_date, field_name="to_date")
    if from_date is not None and to_date is not None and from_date > to_date:
        raise BackfillError("backfill_error invalid_date_range")

    batch_size = _positive_int(str(args.batch_size), field_name="batch_size")
    sleep_ms = _non_negative_int(str(args.sleep_ms), field_name="sleep_ms")

    max_pages: Optional[int]
    if args.max_pages is None:
        max_pages = None
    else:
        max_pages = _positive_int(str(args.max_pages), field_name="max_pages")

    max_fixtures: Optional[int]
    if args.max_fixtures is None:
        max_fixtures = None
    else:
        max_fixtures = _positive_int(str(args.max_fixtures), field_name="max_fixtures")

    return BackfillConfig(
        league_id=league_id,
        seasons=seasons,
        db_path=db_path,
        from_date=from_date,
        to_date=to_date,
        batch_size=batch_size,
        sleep_ms=sleep_ms,
        max_pages=max_pages,
        max_fixtures=max_fixtures,
    )


def _normalize_fixture_row(
    item: Dict[str, Any],
    *,
    fallback_league_id: int,
    fallback_season: int,
    season_order_index: int,
    page_number: int,
    item_index: int,
    stats: BackfillStats,
) -> Optional[NormalizedFixtureRow]:
    fixture_block = item.get("fixture") if isinstance(item, dict) else {}
    if not isinstance(fixture_block, dict):
        fixture_block = {}
    league_block = item.get("league") if isinstance(item, dict) else {}
    if not isinstance(league_block, dict):
        league_block = {}
    teams_block = item.get("teams") if isinstance(item, dict) else {}
    if not isinstance(teams_block, dict):
        teams_block = {}
    goals_block = item.get("goals") if isinstance(item, dict) else {}
    if not isinstance(goals_block, dict):
        goals_block = {}

    status = str((fixture_block.get("status") or {}).get("short") or "").strip().upper()
    if status != "FT":
        stats.skipped_non_ft += 1
        return None

    goals_home = _parse_int(goals_block.get("home"))
    goals_away = _parse_int(goals_block.get("away"))
    if goals_home is None or goals_away is None:
        stats.skipped_missing_goals += 1
        return None

    kickoff_utc = normalize_iso_kickoff_to_utc_z(fixture_block.get("date"))
    if kickoff_utc is None:
        stats.skipped_unparsable_kickoff += 1
        return None

    fixture_id = _parse_int(fixture_block.get("id"))
    league_id = _parse_int(league_block.get("id")) or fallback_league_id
    season = _parse_int(league_block.get("season")) or fallback_season

    home_team = str((teams_block.get("home") or {}).get("name") or "").strip()
    away_team = str((teams_block.get("away") or {}).get("name") or "").strip()

    if fixture_id is None or fixture_id <= 0:
        return None
    if league_id <= 0 or season <= 0:
        return None
    if not home_team or not away_team:
        return None

    return NormalizedFixtureRow(
        fixture_id=int(fixture_id),
        league_id=int(league_id),
        season=int(season),
        kickoff_utc=str(kickoff_utc),
        status="FT",
        home_team=home_team,
        away_team=away_team,
        goals_home=int(goals_home),
        goals_away=int(goals_away),
        season_order_index=int(season_order_index),
        page_number=int(page_number),
        item_index=int(item_index),
    )


def _paging_total_or_single_page(fetch_out: Dict[str, Any]) -> int:
    paging = fetch_out.get("paging")
    if not isinstance(paging, dict):
        return 1
    current = _parse_int(paging.get("current"))
    total = _parse_int(paging.get("total"))
    if current is None or total is None:
        return 1
    if current <= 0 or total <= 0:
        return 1
    return int(total)


def _extract_paging_values(fetch_out: Dict[str, Any]) -> tuple[Optional[int], Optional[int]]:
    paging = fetch_out.get("paging")
    if not isinstance(paging, dict):
        return None, None
    return _parse_int(paging.get("current")), _parse_int(paging.get("total"))


def _preview_api_errors(errors: Any, *, limit: int = 3) -> List[str]:
    if isinstance(errors, dict):
        preview: List[str] = []
        for idx, (key, value) in enumerate(errors.items()):
            if idx >= limit:
                break
            preview.append(f"{key}={value}")
        return preview
    if isinstance(errors, list):
        return [str(item) for item in errors[:limit]]
    if errors is None:
        return []
    return [str(errors)]


def _print_fetch_failure_diagnostic(
    *,
    config: BackfillConfig,
    season: int,
    fetch_out: Dict[str, Any],
    api_error: Optional[Dict[str, Any]],
    rate_limited: bool,
) -> None:
    paging_current, paging_total = _extract_paging_values(fetch_out)
    reason = "rate_limited" if rate_limited else "api_error"
    errors_preview: List[str] = []
    if isinstance(api_error, dict) and api_error:
        reason = str(api_error.get("reason") or reason)
        errors_preview = _preview_api_errors(api_error.get("errors"), limit=3)

    print(
        "backfill_fetch_diagnostic "
        f"league_id={config.league_id} "
        f"season={season} "
        f"paging_current={paging_current} "
        f"paging_total={paging_total} "
        f"reason={reason} "
        f"errors_preview={errors_preview}",
        file=sys.stderr,
    )


def _fetch_and_normalize(config: BackfillConfig) -> tuple[List[NormalizedFixtureRow], BackfillStats]:
    stats = BackfillStats()
    deduped: Dict[int, NormalizedFixtureRow] = {}
    dedupe_key_by_id: Dict[int, tuple[int, int, int]] = {}
    dedupe_pos_by_id: Dict[int, int] = {}

    request_index = 0

    for season_order_index, season in enumerate(config.seasons):
        if request_index > 0 and config.sleep_ms > 0:
            time.sleep(float(config.sleep_ms) / 1000.0)

        fetch_out = api_football_service.fetch_fixtures_by_league_season_meta(
            league_id=config.league_id,
            season=season,
            from_date=config.from_date,
            to_date=config.to_date,
            status="FT",
        )
        request_index += 1

        raw_api_error = fetch_out.get("api_error")
        fetch_rate_limited = bool(fetch_out.get("rate_limited", False))
        if isinstance(raw_api_error, dict) and raw_api_error:
            _print_fetch_failure_diagnostic(
                config=config,
                season=season,
                fetch_out=fetch_out,
                api_error=raw_api_error,
                rate_limited=fetch_rate_limited,
            )
            reason = str(raw_api_error.get("reason") or "api_error")
            raise BackfillError(f"backfill_error api_error={reason}")

        if fetch_rate_limited:
            _print_fetch_failure_diagnostic(
                config=config,
                season=season,
                fetch_out=fetch_out,
                api_error=None,
                rate_limited=True,
            )
            raise BackfillError("backfill_error rate_limited=true")

        fixtures = fetch_out.get("fixtures")
        if not isinstance(fixtures, list):
            fixtures = []
        stats.fetched += len(fixtures)

        for item_index, item in enumerate(fixtures):
            if not isinstance(item, dict):
                continue
            normalized_row = _normalize_fixture_row(
                item,
                fallback_league_id=config.league_id,
                fallback_season=season,
                season_order_index=season_order_index,
                page_number=1,
                item_index=item_index,
                stats=stats,
            )
            if normalized_row is None:
                continue

            row_key = (
                int(normalized_row.season_order_index),
                int(normalized_row.page_number),
                int(normalized_row.fixture_id),
            )
            fixture_id = int(normalized_row.fixture_id)
            existing_key = dedupe_key_by_id.get(fixture_id)
            existing_pos = dedupe_pos_by_id.get(fixture_id, -1)
            if (
                existing_key is None
                or row_key > existing_key
                or (row_key == existing_key and int(normalized_row.item_index) > existing_pos)
            ):
                deduped[fixture_id] = normalized_row
                dedupe_key_by_id[fixture_id] = row_key
                dedupe_pos_by_id[fixture_id] = int(normalized_row.item_index)

    return list(deduped.values()), stats


def _open_sqlite_rw(db_path: str) -> sqlite3.Connection:
    if str(db_path).strip() == ":memory:":
        return sqlite3.connect(":memory:")
    return sqlite3.connect(f"file:{db_path}?mode=rw", uri=True)


def _fixtures_results_columns(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute("PRAGMA table_info(fixtures_results)").fetchall()
    return {str(row[1]) for row in rows}


def _validate_schema(conn: sqlite3.Connection) -> bool:
    required = {
        "fixture_id",
        "league_id",
        "season",
        "kickoff_utc",
        "status",
        "home_team",
        "away_team",
        "goals_home",
        "goals_away",
    }
    columns = _fixtures_results_columns(conn)
    missing = sorted(required - columns)
    if missing:
        raise BackfillError(
            "backfill_error missing_columns=" + ",".join(missing)
        )
    return "updated_at_utc" in columns


def _existing_fixture_ids(
    conn: sqlite3.Connection,
    fixture_ids: List[int],
    *,
    batch_size: int,
) -> set[int]:
    out: set[int] = set()
    if not fixture_ids:
        return out

    for chunk in _chunked(fixture_ids, max(1, int(batch_size))):
        placeholders = ",".join("?" for _ in chunk)
        rows = conn.execute(
            f"SELECT fixture_id FROM fixtures_results WHERE fixture_id IN ({placeholders})",
            [int(fid) for fid in chunk],
        ).fetchall()
        for row in rows:
            out.add(int(row[0]))
    return out


def _build_upsert_sql(has_updated_at_utc: bool) -> str:
    if has_updated_at_utc:
        return """
            INSERT INTO fixtures_results (
                fixture_id,
                league_id,
                season,
                kickoff_utc,
                status,
                home_team,
                away_team,
                goals_home,
                goals_away,
                updated_at_utc
            )
            VALUES (
                :fixture_id,
                :league_id,
                :season,
                :kickoff_utc,
                :status,
                :home_team,
                :away_team,
                :goals_home,
                :goals_away,
                :updated_at_utc
            )
            ON CONFLICT(fixture_id)
            DO UPDATE SET
                league_id = excluded.league_id,
                season = excluded.season,
                kickoff_utc = excluded.kickoff_utc,
                status = excluded.status,
                home_team = excluded.home_team,
                away_team = excluded.away_team,
                goals_home = excluded.goals_home,
                goals_away = excluded.goals_away,
                updated_at_utc = excluded.updated_at_utc
        """
    return """
        INSERT INTO fixtures_results (
            fixture_id,
            league_id,
            season,
            kickoff_utc,
            status,
            home_team,
            away_team,
            goals_home,
            goals_away
        )
        VALUES (
            :fixture_id,
            :league_id,
            :season,
            :kickoff_utc,
            :status,
            :home_team,
            :away_team,
            :goals_home,
            :goals_away
        )
        ON CONFLICT(fixture_id)
        DO UPDATE SET
            league_id = excluded.league_id,
            season = excluded.season,
            kickoff_utc = excluded.kickoff_utc,
            status = excluded.status,
            home_team = excluded.home_team,
            away_team = excluded.away_team,
            goals_home = excluded.goals_home,
            goals_away = excluded.goals_away
    """


def _persist_rows(
    conn: sqlite3.Connection,
    rows_to_write: List[NormalizedFixtureRow],
    *,
    batch_size: int,
    has_updated_at_utc: bool,
) -> None:
    if not rows_to_write:
        return

    sql = _build_upsert_sql(has_updated_at_utc)
    updated_at_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    allow_synthetic = _synthetic_ids_allowed()
    payloads: List[Dict[str, Any]] = []
    for row in rows_to_write:
        fixture_id = int(row.fixture_id)
        if fixture_id >= SYNTHETIC_FIXTURE_ID_THRESHOLD and not allow_synthetic:
            raise BackfillError(
                f"backfill_error refusing synthetic fixture_id={fixture_id} "
                f"(>= {SYNTHETIC_FIXTURE_ID_THRESHOLD}) while DATA_SOURCE_MODE is not "
                "'free_tier'. Set ALLOW_SYNTHETIC_FIXTURE_IDS=1 only for reviewed backfills."
            )
        payload: Dict[str, Any] = {
            "fixture_id": fixture_id,
            "league_id": int(row.league_id),
            "season": int(row.season),
            "kickoff_utc": str(row.kickoff_utc),
            "status": str(row.status),
            "home_team": str(row.home_team),
            "away_team": str(row.away_team),
            "goals_home": int(row.goals_home),
            "goals_away": int(row.goals_away),
        }
        if has_updated_at_utc:
            payload["updated_at_utc"] = updated_at_utc
        payloads.append(payload)

    try:
        conn.execute("BEGIN")
        for chunk in _chunked(payloads, max(1, int(batch_size))):
            conn.executemany(sql, list(chunk))
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def run_backfill(config: BackfillConfig) -> BackfillStats:
    if config.db_path != ":memory:" and not os.path.exists(config.db_path):
        raise BackfillError(
            f"backfill_error missing_db_path={config.db_path}"
        )

    deduped_rows, stats = _fetch_and_normalize(config)
    rows_to_write = sorted(
        deduped_rows,
        key=lambda item: (int(item.season), str(item.kickoff_utc), int(item.fixture_id)),
    )
    if config.max_fixtures is not None:
        rows_to_write = rows_to_write[: int(config.max_fixtures)]

    conn = _open_sqlite_rw(config.db_path)
    try:
        has_updated_at_utc = _validate_schema(conn)

        fixture_ids = [int(row.fixture_id) for row in rows_to_write]
        existing_ids = _existing_fixture_ids(
            conn,
            fixture_ids,
            batch_size=config.batch_size,
        )
        ids_to_write = set(fixture_ids)
        stats.inserted = len(ids_to_write - existing_ids)
        stats.updated = len(ids_to_write & existing_ids)

        try:
            _persist_rows(
                conn,
                rows_to_write,
                batch_size=config.batch_size,
                has_updated_at_utc=has_updated_at_utc,
            )
        except BackfillError:
            raise
        except Exception as exc:
            raise BackfillError(f"backfill_error write_failed={exc}") from exc
    finally:
        conn.close()

    return stats


def _summary_line(config: BackfillConfig, stats: BackfillStats) -> str:
    seasons_text = "[" + ",".join(str(season) for season in config.seasons) + "]"
    return (
        "backfill_summary "
        f"league_id={config.league_id} "
        f"seasons={seasons_text} "
        f"fetched={stats.fetched} "
        f"inserted={stats.inserted} "
        f"updated={stats.updated} "
        f"skipped_non_ft={stats.skipped_non_ft} "
        f"skipped_missing_goals={stats.skipped_missing_goals} "
        f"skipped_unparsable_kickoff={stats.skipped_unparsable_kickoff}"
    )


def main(argv: Optional[Sequence[str]] = None) -> int:
    try:
        config = _parse_config(argv)
        if config.max_pages is not None:
            print(
                "backfill_warning max_pages_ignored pagination_not_supported "
                f"value={config.max_pages}",
                file=sys.stderr,
            )
        stats = run_backfill(config)
    except BackfillError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001
        print(f"backfill_error unexpected={exc}", file=sys.stderr)
        return 1

    print(_summary_line(config, stats))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
