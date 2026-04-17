from __future__ import annotations

import json
import logging
import os
import sqlite3
import threading
import time
from datetime import date, datetime, time as dt_time, timedelta, timezone
from typing import Any, Dict, List, Literal, Optional, Tuple

from apscheduler.schedulers.background import BackgroundScheduler

from backend import database
from backend.papertrade_scope import (
    ALLOWED_SYNC_BOOKMAKER_IDS,
    EXEC_BOOKMAKER_IDS,
    REF_BOOKMAKER_ID,
    TARGET_BOOKMAKER_ID,
    TARGET_MARKET_IDS,
)
from backend.services import (
    api_football_service,
    fixture_statistics_service,
    match_status_service,
    odds_snapshots_service,
    partidos_sync_service,
    pipeline_alerts_service,
    unified_data_source, # Added this line
)
from backend.services.sqlite_path import normalize_sqlite_path
from scripts import compute_prematch_value_signals as compute_signals
from scripts import ingest_fixtures_results as ingest_script
from scripts.papertrade_value_signals import (
    ensure_paper_bets_schema,
    get_fixture_ids_requiring_statistics_recovery,
    list_pending_stats_recovery_candidates,
    pick_paper_bets,
)

logger = logging.getLogger(__name__)

RUN_STATUS_PENDING = "pending"
RUN_STATUS_RUNNING = "running"
RUN_STATUS_SUCCESS = "success"
RUN_STATUS_WARNING = "warning"
RUN_STATUS_FAILED = "failed"
RUN_STATUSES: tuple[str, ...] = (
    RUN_STATUS_PENDING,
    RUN_STATUS_RUNNING,
    RUN_STATUS_SUCCESS,
    RUN_STATUS_WARNING,
    RUN_STATUS_FAILED,
)

RUN_SOURCE_MANUAL = "manual"
RUN_SOURCE_SCHEDULER = "scheduler"

_WORKER_LOCK = threading.Lock()
_WORKER_STATE_LOCK = threading.Lock()
_WORKER_THREAD: Optional[threading.Thread] = None
_SCHEDULER_LOCK = threading.Lock()
_SCHEDULER: Optional[BackgroundScheduler] = None


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _utc_now_z() -> str:
    return _utc_now().replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _normalize_date_iso(value: str | date) -> str:
    if isinstance(value, date):
        return value.isoformat()
    return date.fromisoformat(str(value).strip()).isoformat()


def _parse_iso_datetime(value: object) -> Optional[datetime]:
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
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _db_path() -> str:
    raw = os.getenv("DATABASE_PATH", database.DATABASE_PATH)
    return normalize_sqlite_path(raw)


def _connect_db() -> sqlite3.Connection:
    conn = sqlite3.connect(_db_path(), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def _decode_json(value: object, fallback: Any) -> Any:
    if value is None:
        return fallback
    raw = str(value).strip()
    if not raw:
        return fallback
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return fallback


def _normalize_pipeline_status(value: object) -> str:
    raw = str(value or "").strip().lower()
    if raw == "skipped":
        return "skipped"
    if raw in RUN_STATUSES:
        return raw
    if raw in {"warn", "degraded", "success_degraded"}:
        return RUN_STATUS_WARNING
    raise ValueError(f"Unsupported pipeline status: {value!r}")


def _details_has_warnings(value: Any) -> bool:
    try:
        if isinstance(value, dict):
            for key, item in value.items():
                key_norm = str(key).strip().lower()
                if key_norm == "status" and str(item or "").strip().lower() in {"warn", "warning", "degraded", "success_degraded"}:
                    return True
                if key_norm in {"error", "api_error"} and item is not None and item != "" and item != [] and item != {}:
                    return True
                if key_norm == "errors":
                    if isinstance(item, list) and len(item) > 0:
                        return True
                    if isinstance(item, (int, float)) and float(item) > 0:
                        return True
                    if item is not None and item != "" and item != [] and item != {} and item != 0 and item != 0.0:
                        return True
                if _details_has_warnings(item):
                    return True
            return False
        if isinstance(value, list):
            return any(_details_has_warnings(item) for item in value)
    except TypeError:
        # Defensive: handle unhashable types or unexpected comparisons
        logger.warning("_details_has_warnings: TypeError on value type=%s", type(value).__name__)
    return False


def _step_status_from_result(step_status: object, details: Dict[str, Any]) -> str:
    normalized = _normalize_pipeline_status(step_status)
    if normalized in {RUN_STATUS_FAILED, "skipped", RUN_STATUS_WARNING}:
        return normalized
    if normalized == RUN_STATUS_SUCCESS and _details_has_warnings(details):
        return RUN_STATUS_WARNING
    return normalized


def _run_row_to_dict(row: sqlite3.Row) -> Dict[str, Any]:
    return {
        "id": int(row["id"]),
        "operating_day_utc": str(row["operating_day_utc"]),
        "status": str(row["status"]),
        "trigger_source": str(row["trigger_source"]),
        "requested_by": str(row["requested_by"]) if row["requested_by"] is not None else None,
        "dry_run": bool(int(row["dry_run"])),
        "created_at_utc": str(row["created_at_utc"]),
        "started_at_utc": str(row["started_at_utc"]) if row["started_at_utc"] is not None else None,
        "finished_at_utc": str(row["finished_at_utc"]) if row["finished_at_utc"] is not None else None,
        "updated_at_utc": str(row["updated_at_utc"]),
        "error_message": str(row["error_message"]) if row["error_message"] is not None else None,
        "summary": _decode_json(row["summary_json"], {}),
        "logs": _decode_json(row["logs_json"], []),
        "settle_only": bool(int(row["settle_only"])) if row["settle_only"] is not None else False,
    }


def ensure_pipeline_runs_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS pipeline_runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            operating_day_utc TEXT NOT NULL,
            status TEXT NOT NULL,
            trigger_source TEXT NOT NULL,
            requested_by TEXT,
            dry_run INTEGER NOT NULL DEFAULT 0 CHECK (dry_run IN (0, 1)),
            created_at_utc TEXT NOT NULL,
            started_at_utc TEXT,
            finished_at_utc TEXT,
            updated_at_utc TEXT NOT NULL,
            error_message TEXT,
            summary_json TEXT NOT NULL DEFAULT '{}',
            logs_json TEXT NOT NULL DEFAULT '[]'
        )
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_pipeline_runs_operating_day_status
        ON pipeline_runs (operating_day_utc, status, id DESC)
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_pipeline_runs_created
        ON pipeline_runs (created_at_utc DESC, id DESC)
        """
    )
    # Incremental migration: settle_only column
    try:
        conn.execute("ALTER TABLE pipeline_runs ADD COLUMN settle_only INTEGER NOT NULL DEFAULT 0")
    except sqlite3.OperationalError as e:
        if "duplicate column" not in str(e).lower():
            raise
    conn.commit()


def list_pipeline_runs(limit: int = 20, offset: int = 0) -> List[Dict[str, Any]]:
    safe_limit = max(1, min(int(limit), 200))
    safe_offset = max(0, int(offset))
    with _connect_db() as conn:
        ensure_pipeline_runs_schema(conn)
        rows = conn.execute(
            """
            SELECT *
            FROM pipeline_runs
            ORDER BY id DESC
            LIMIT ? OFFSET ?
            """,
            (safe_limit, safe_offset),
        ).fetchall()
    return [_run_row_to_dict(row) for row in rows]


def get_pipeline_run(run_id: int) -> Optional[Dict[str, Any]]:
    run_id_int = int(run_id)
    with _connect_db() as conn:
        ensure_pipeline_runs_schema(conn)
        row = conn.execute(
            """
            SELECT *
            FROM pipeline_runs
            WHERE id = ?
            LIMIT 1
            """,
            (run_id_int,),
        ).fetchone()
    if row is None:
        return None
    return _run_row_to_dict(row)


def enqueue_pipeline_run(
    *,
    operating_day_utc: str,
    dry_run: bool,
    requested_by: Optional[str],
    trigger_source: str,
    force: bool = False,
    settle_only: bool = False,
) -> Dict[str, Any]:
    operating_day_iso = _normalize_date_iso(operating_day_utc)
    dry_run_int = 1 if bool(dry_run) else 0
    settle_only_int = 1 if bool(settle_only) else 0
    source = str(trigger_source or RUN_SOURCE_MANUAL).strip().lower() or RUN_SOURCE_MANUAL
    if source not in {RUN_SOURCE_MANUAL, RUN_SOURCE_SCHEDULER}:
        source = RUN_SOURCE_MANUAL
    now_z = _utc_now_z()

    with _connect_db() as conn:
        ensure_pipeline_runs_schema(conn)

        if not force:
            existing = conn.execute(
                """
                SELECT *
                FROM pipeline_runs
                WHERE operating_day_utc = ?
                  AND dry_run = ?
                  AND settle_only = ?
                  AND status IN (?, ?)
                ORDER BY id DESC
                LIMIT 1
                """,
                (
                    operating_day_iso,
                    dry_run_int,
                    settle_only_int,
                    RUN_STATUS_PENDING,
                    RUN_STATUS_RUNNING,
                ),
            ).fetchone()
            if existing is not None:
                run = _run_row_to_dict(existing)
                run["reused"] = True
                return run
        cur = conn.execute(
            """
            INSERT INTO pipeline_runs (
                operating_day_utc,
                status,
                trigger_source,
                requested_by,
                dry_run,
                settle_only,
                created_at_utc,
                updated_at_utc,
                summary_json,
                logs_json
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, '{}', '[]')
            """,
            (
                operating_day_iso,
                RUN_STATUS_PENDING,
                source,
                str(requested_by).strip() if requested_by is not None else None,
                dry_run_int,
                settle_only_int,
                now_z,
                now_z,
            ),
        )
        run_id = int(cur.lastrowid)
        conn.commit()

        row = conn.execute(
            "SELECT * FROM pipeline_runs WHERE id = ? LIMIT 1",
            (run_id,),
        ).fetchone()
        if row is None:
            raise RuntimeError("Failed to reload newly created pipeline run.")
        run = _run_row_to_dict(row)
        run["reused"] = False

    _start_worker_if_needed()
    return run


def _start_worker_if_needed() -> None:
    global _WORKER_THREAD
    with _WORKER_STATE_LOCK:
        if _WORKER_THREAD is not None and _WORKER_THREAD.is_alive():
            return
        worker = threading.Thread(
            target=_worker_loop,
            name="pipeline-runs-worker",
            daemon=True,
        )
        _WORKER_THREAD = worker
        worker.start()


def _worker_loop() -> None:
    global _WORKER_THREAD
    try:
        with _WORKER_LOCK:
            while True:
                claimed = _claim_next_pending_run()
                if claimed is None:
                    break
                _process_claimed_run(claimed)
    finally:
        with _WORKER_STATE_LOCK:
            _WORKER_THREAD = None


def _claim_next_pending_run() -> Optional[Dict[str, Any]]:
    now_z = _utc_now_z()
    with _connect_db() as conn:
        ensure_pipeline_runs_schema(conn)
        row = conn.execute(
            """
            SELECT *
            FROM pipeline_runs
            WHERE status = ?
            ORDER BY created_at_utc ASC, id ASC
            LIMIT 1
            """,
            (RUN_STATUS_PENDING,),
        ).fetchone()
        if row is None:
            return None
        run_id = int(row["id"])
        cur = conn.execute(
            """
            UPDATE pipeline_runs
            SET status = ?,
                started_at_utc = COALESCE(started_at_utc, ?),
                updated_at_utc = ?,
                error_message = NULL
            WHERE id = ?
              AND status = ?
            """,
            (
                RUN_STATUS_RUNNING,
                now_z,
                now_z,
                run_id,
                RUN_STATUS_PENDING,
            ),
        )
        conn.commit()
        if int(cur.rowcount or 0) <= 0:
            return None
        refreshed = conn.execute(
            "SELECT * FROM pipeline_runs WHERE id = ? LIMIT 1",
            (run_id,),
        ).fetchone()
    if refreshed is None:
        return None
    return _run_row_to_dict(refreshed)


def _update_run_completion(
    *,
    run_id: int,
    status: Literal["success", "warning", "failed"],
    summary: Dict[str, Any],
    logs: List[Dict[str, Any]],
    error_message: Optional[str],
) -> None:
    finished_at = _utc_now_z()
    persisted_status = _normalize_pipeline_status(status)
    with _connect_db() as conn:
        ensure_pipeline_runs_schema(conn)
        conn.execute(
            """
            UPDATE pipeline_runs
            SET status = ?,
                finished_at_utc = ?,
                updated_at_utc = ?,
                error_message = ?,
                summary_json = ?,
                logs_json = ?
            WHERE id = ?
            """,
            (
                persisted_status,
                finished_at,
                finished_at,
                str(error_message).strip() if error_message is not None else None,
                json.dumps(summary, ensure_ascii=True, separators=(",", ":")),
                json.dumps(logs, ensure_ascii=True, separators=(",", ":")),
                int(run_id),
            ),
        )
        conn.commit()


def _process_claimed_run(run: Dict[str, Any]) -> None:
    run_id = int(run["id"])
    operating_day_utc = str(run["operating_day_utc"])
    dry_run = bool(run["dry_run"])
    settle_only = bool(run.get("settle_only", False))
    logger.info(
        "Starting pipeline run id=%s operating_day_utc=%s dry_run=%s source=%s",
        run_id,
        operating_day_utc,
        dry_run,
        run.get("trigger_source"),
    )

    started_at = _utc_now_z()
    logs: List[Dict[str, Any]] = []
    steps: List[Dict[str, Any]] = []
    summary: Dict[str, Any] = {
        "run_id": run_id,
        "operating_day_utc": operating_day_utc,
        "dry_run": dry_run,
        "started_at_utc": started_at,
        "steps": steps,
    }

    def _append_log(level: str, message: str, **extra: Any) -> None:
        logs.append(
            {
                "ts": _utc_now_z(),
                "level": str(level).lower(),
                "message": str(message),
                "extra": extra if extra else {},
            }
        )

    def _execute_step(
        step_name: str,
        fn,
    ) -> Dict[str, Any]:
        step_started = _utc_now_z()
        perf_started = time.perf_counter()
        _append_log("info", f"{step_name}: start")
        try:
            step_status, details = fn()
            details_dict = details if isinstance(details, dict) else {"value": details}
            safe_status = _step_status_from_result(step_status, details_dict)
            log_level = "warning" if safe_status == RUN_STATUS_WARNING else "info"
            _append_log(log_level, f"{step_name}: {safe_status}")
            return {
                "name": step_name,
                "status": safe_status,
                "details": details_dict,
                "started_at_utc": step_started,
                "finished_at_utc": _utc_now_z(),
                "duration_ms": round((time.perf_counter() - perf_started) * 1000.0, 2),
            }
        except Exception as exc:
            _append_log("error", f"{step_name}: failed", error=str(exc))
            failed_step = {
                "name": step_name,
                "status": "failed",
                "details": {"error": str(exc)},
                "started_at_utc": step_started,
                "finished_at_utc": _utc_now_z(),
                "duration_ms": round((time.perf_counter() - perf_started) * 1000.0, 2),
            }
            steps.append(failed_step)
            raise

    pipeline_error: Optional[Exception] = None
    try:
        if settle_only:
            # Settle-only mode: sync results + settle + CLV capture only
            steps.append(_execute_step("sync_results_commit", lambda: _step_sync_results_commit(dry_run)))
            steps.append(_execute_step("settle_paper_bets", lambda: _step_settle_paper_bets(dry_run)))
            steps.append(_execute_step("capture_clv", lambda: _step_capture_clv(dry_run)))
        else:
            steps.append(_execute_step("ingest_fixtures_results", lambda: _step_ingest_fixtures_results(operating_day_utc, dry_run)))
            steps.append(_execute_step("sync_partidos_table", _step_sync_partidos))
            steps.append(_execute_step("sync_odds_snapshots", lambda: _step_sync_odds(operating_day_utc, dry_run)))
            steps.append(_execute_step("prefetch_upcoming_odds", lambda: _step_prefetch_upcoming_odds(operating_day_utc, dry_run)))
            steps.append(_execute_step("capture_betfair_odds", lambda: _step_capture_betfair_odds(dry_run)))
            steps.append(_execute_step("compute_value_signals", lambda: _step_compute_signals(operating_day_utc, dry_run)))
            steps.append(_execute_step("pick_paper_bets", lambda: _step_pick_paper_bets(operating_day_utc, dry_run)))
            steps.append(_execute_step("sync_results_dry_run", _step_sync_results_dry_run))
            steps.append(_execute_step("sync_results_commit", lambda: _step_sync_results_commit(dry_run)))
            steps.append(_execute_step("ingest_fixture_statistics", lambda: _step_ingest_fixture_statistics(dry_run)))
            steps.append(_execute_step("settle_paper_bets", lambda: _step_settle_paper_bets(dry_run)))
            steps.append(_execute_step("capture_clv", lambda: _step_capture_clv(dry_run)))
            steps.append(_execute_step("check_calibration", lambda: _step_check_calibration(dry_run)))
            steps.append(_execute_step("cleanup_old_data", lambda: ("success", cleanup_old_data())))
    except Exception as exc:
        pipeline_error = exc
        logger.exception("Pipeline run failed id=%s operating_day_utc=%s", run_id, operating_day_utc)
    finally:
        # Always mark the run as completed — prevents stuck-in-"running" state.
        try:
            if pipeline_error is not None:
                summary["finished_at_utc"] = _utc_now_z()
                summary["success"] = False
                summary["status"] = RUN_STATUS_FAILED
                summary["degraded"] = False
                summary["error_message"] = str(pipeline_error)
                _update_run_completion(
                    run_id=run_id,
                    status="failed",
                    summary=summary,
                    logs=logs,
                    error_message=str(pipeline_error),
                )
            else:
                has_warnings = any(str(step.get("status")).strip().lower() == RUN_STATUS_WARNING for step in steps)
                final_status = RUN_STATUS_WARNING if has_warnings else RUN_STATUS_SUCCESS
                summary["finished_at_utc"] = _utc_now_z()
                summary["success"] = True
                summary["status"] = final_status
                summary["degraded"] = has_warnings
                summary["warning_step_count"] = sum(
                    1 for step in steps if str(step.get("status")).strip().lower() == RUN_STATUS_WARNING
                )
                _update_run_completion(
                    run_id=run_id,
                    status=final_status,
                    summary=summary,
                    logs=logs,
                    error_message=None,
                )
        except Exception as completion_exc:
            # Last resort: force-mark as failed directly to prevent stuck-in-running.
            logger.critical(
                "CRITICAL: Failed to update run completion for id=%s, forcing to failed: %s",
                run_id, completion_exc,
            )
            try:
                with _connect_db() as emergency_conn:
                    emergency_conn.execute(
                        "UPDATE pipeline_runs SET status = ?, finished_at_utc = ?, updated_at_utc = ?, error_message = ? WHERE id = ?",
                        (RUN_STATUS_FAILED, _utc_now_z(), _utc_now_z(), f"completion_error: {completion_exc}", int(run_id)),
                    )
                    emergency_conn.commit()
            except Exception:
                logger.critical("CRITICAL: Emergency status update also failed for run id=%s", run_id)
        _dispatch_operational_alert_after_run(run_id=run_id)
        if pipeline_error is None:
            logger.info("Pipeline run completed id=%s operating_day_utc=%s", run_id, operating_day_utc)


def _step_ingest_fixtures_results(operating_day_utc: str, dry_run: bool) -> Tuple[str, Dict[str, Any]]:
    if dry_run:
        return "skipped", {"reason": "dry_run_no_external_ingest"}

    from backend.config import get_pipeline_league_ids, DATA_SOURCE_MODE
    from backend.league_registry import resolve_season

    api_key = os.getenv("API_FOOTBALL_KEY", "").strip()
    if not api_key:
        if DATA_SOURCE_MODE == "free_tier":
            api_key = "free_tier_fake_key"
        else:
            raise RuntimeError("API_FOOTBALL_KEY is required for ingest_fixtures_results step.")

    past_days = int(os.getenv("PAST_DAYS", "7"))
    days_ahead = int(os.getenv("DAYS_AHEAD", "14"))
    base_url = os.getenv("API_FOOTBALL_BASE", ingest_script.BASE_URL).strip() or ingest_script.BASE_URL
    ref_date = _normalize_date_iso(operating_day_utc)
    ref_date_obj = date.fromisoformat(ref_date)

    league_ids = get_pipeline_league_ids()
    per_league: Dict[int, Dict[str, Any]] = {}
    total = {"fixtures_processed": 0, "rows_inserted": 0, "rows_updated": 0}

    for league_id in league_ids:
        season = resolve_season(league_id, reference_date=ref_date_obj)
        config = ingest_script.Config(
            api_key=api_key,
            database_path=_db_path(),
            league_id=league_id,
            season=season,
            past_days=past_days,
            days_ahead=days_ahead,
            reference_date=ref_date,
            base_url=base_url,
        )
        summary = ingest_script.ingest(config)
        per_league[league_id] = summary
        per_league[league_id]["season"] = season
        for k in total:
            total[k] += summary.get(k, 0)

    return "success", {
        "league_ids": league_ids,
        **total,
        "per_league": per_league,
    }


def _step_sync_partidos() -> Tuple[str, Dict[str, Any]]:
    from backend.config import get_pipeline_league_ids
    from backend.league_registry import LEAGUES
    db = database.SessionLocal()
    try:
        combined: Dict[str, int] = {"fixtures_seen": 0, "inserted": 0, "updated": 0, "skipped": 0}
        for lid in get_pipeline_league_ids():
            label = LEAGUES.get(lid, {}).get("name", f"League {lid}")
            summary = partidos_sync_service.sync_league_fixtures_to_partidos(
                db=db, league_id=lid, league_label=label,
            )
            for k in combined:
                combined[k] += summary.get(k, 0)
    finally:
        db.close()
    return "success", combined


def _fixtures_scope_for_operating_day(
    conn: sqlite3.Connection,
    operating_day_utc: str,
) -> Tuple[List[int], Dict[int, Tuple[Optional[str], Optional[str]]], Dict[str, int]]:
    rows = conn.execute(
        """
        SELECT fixture_id, home_team, away_team, status
        FROM fixtures_results
        WHERE kickoff_utc LIKE ?
          AND fixture_id < 9000000000000
        ORDER BY kickoff_utc ASC, fixture_id ASC
        """,
        (f"{_normalize_date_iso(operating_day_utc)}%",),
    ).fetchall()

    fixture_ids: List[int] = []
    teams: Dict[int, Tuple[Optional[str], Optional[str]]] = {}
    status_buckets = {
        "total_rows": 0,
        "eligible_sched_or_live": 0,
        "skipped_other_status": 0,
    }

    for row in rows:
        status_buckets["total_rows"] += 1
        fixture_id = int(row["fixture_id"])
        status = str(row["status"]).strip().upper() if row["status"] is not None else None
        category = match_status_service.classify_provider_status(status)
        if category not in {
            match_status_service.STATUS_CATEGORY_SCHED,
            match_status_service.STATUS_CATEGORY_LIVE,
        }:
            status_buckets["skipped_other_status"] += 1
            continue
        status_buckets["eligible_sched_or_live"] += 1
        fixture_ids.append(fixture_id)
        teams[fixture_id] = (
            str(row["home_team"]).strip() if row["home_team"] is not None else None,
            str(row["away_team"]).strip() if row["away_team"] is not None else None,
        )
    return fixture_ids, teams, status_buckets


def _odds_sync_max_fixture_id_digits() -> Optional[int]:
    mode = str(getattr(unified_data_source, "DATA_SOURCE_MODE", "") or "").strip().lower()
    if mode == "api_football":
        return odds_snapshots_service.API_FOOTBALL_ODDS_FIXTURE_ID_MAX_DIGITS
    return None


def _odds_sync_bookmaker_status(result: Dict[str, Any]) -> str:
    issue_count = (
        int(result.get("incompatible_fixture_ids_count", 0) or 0)
        + int(result.get("remote_error_count", 0) or 0)
        + int(result.get("local_error_count", 0) or 0)
    )
    return RUN_STATUS_WARNING if issue_count > 0 else "ok"


def _summarize_odds_sync_step(
    fixture_ids: List[int],
    combined_result: Dict[str, Any],
    max_fixture_id_digits: Optional[int],
) -> Dict[str, Any]:
    incompatible_fixture_ids: set[int] = set()
    remote_error_fixture_ids: set[int] = set()
    local_error_fixture_ids: set[int] = set()
    bookmakers_with_warnings: List[str] = []

    for bookmaker_key, bookmaker_result in combined_result.items():
        if not isinstance(bookmaker_result, dict):
            continue
        if str(bookmaker_result.get("status") or "").strip().lower() in {"warn", "warning", "degraded"}:
            bookmakers_with_warnings.append(str(bookmaker_key))
        incompatible_fixture_ids.update(
            int(fixture_id)
            for fixture_id in bookmaker_result.get("incompatible_fixture_ids", [])
        )
        remote_error_fixture_ids.update(
            int(fixture_id)
            for fixture_id in bookmaker_result.get("remote_error_fixture_ids", [])
        )
        local_error_fixture_ids.update(
            int(fixture_id)
            for fixture_id in bookmaker_result.get("local_error_fixture_ids", [])
        )

    summary = {
        "eligible_fixture_ids_count": max(0, len(fixture_ids) - len(incompatible_fixture_ids)),
        "incompatible_fixture_ids_count": len(incompatible_fixture_ids),
        "incompatible_fixture_ids": sorted(incompatible_fixture_ids),
        "remote_error_fixture_ids_count": len(remote_error_fixture_ids),
        "remote_error_fixture_ids": sorted(remote_error_fixture_ids),
        "local_error_fixture_ids_count": len(local_error_fixture_ids),
        "local_error_fixture_ids": sorted(local_error_fixture_ids),
        "bookmakers_with_warnings": sorted(set(bookmakers_with_warnings)),
    }
    if max_fixture_id_digits is not None:
        summary["provider_fixture_id_constraint"] = (
            f"fixture_id_digits <= {int(max_fixture_id_digits)} for odds lookup"
        )
    return summary


def _step_sync_odds(operating_day_utc: str, dry_run: bool) -> Tuple[str, Dict[str, Any]]:
    with _connect_db() as conn:
        ensure_pipeline_runs_schema(conn)
        try:
            conn.execute("SELECT 1 FROM fixtures_results LIMIT 1")
        except sqlite3.OperationalError:
            return "skipped", {"reason": "fixtures_results_missing"}

        fixture_ids, fixture_teams, scope_stats = _fixtures_scope_for_operating_day(
            conn=conn,
            operating_day_utc=operating_day_utc,
        )

    if not fixture_ids:
        return "skipped", {"reason": "no_sched_or_live_fixtures_for_operating_day", **scope_stats}

    if dry_run:
        return "skipped", {
            "reason": "dry_run_no_external_odds_sync",
            "fixture_ids_count": len(fixture_ids),
            **scope_stats,
        }

    # We let config/unified_data_source validate api_key vs free_tier constraints internally.

    captured_at_utc = _utc_now_z()
    allowed_market_ids = tuple(int(m) for m in TARGET_MARKET_IDS)
    combined_result: Dict[str, Any] = {}
    max_fixture_id_digits = _odds_sync_max_fixture_id_digits()

    # Sync execution bookmaker (1xBet) and reference bookmaker (Pinnacle).
    for bk_id in ALLOWED_SYNC_BOOKMAKER_IDS:
        try:
            with _connect_db() as conn:
                odds_snapshots_service.ensure_odds_snapshots_schema(conn)
                result = odds_snapshots_service.sync_odds_for_fixture_ids(
                    conn=conn,
                    fixture_ids=fixture_ids,
                    fetch_fixture_odds=lambda fixture_id, _bk=bk_id: unified_data_source.get_prematch_odds(
                        int(fixture_id),
                        bookmaker_id=int(_bk),
                    ),
                    source=compute_signals.SOURCE_ACTIVE,
                    captured_at_utc=captured_at_utc,
                    is_closing=False,
                    fixture_teams_by_id=fixture_teams,
                    allowed_bookmaker_ids=(int(bk_id),),
                    allowed_market_ids=allowed_market_ids,
                    max_fixture_id_digits=max_fixture_id_digits,
                )
                conn.commit()
            bookmaker_status = _odds_sync_bookmaker_status(result)
            if bookmaker_status == RUN_STATUS_WARNING:
                logger.warning(
                    "Odds sync bookmaker=%s degraded: requested=%s eligible=%s incompatible=%s remote_errors=%s local_errors=%s",
                    bk_id,
                    result.get("requested", 0),
                    result.get("eligible", 0),
                    result.get("incompatible_fixture_ids_count", 0),
                    result.get("remote_error_count", 0),
                    result.get("local_error_count", 0),
                )
            combined_result[f"bookmaker_{bk_id}"] = {"status": bookmaker_status, **result}
        except Exception as exc:  # noqa: BLE001
            if bk_id == REF_BOOKMAKER_ID:
                # Pinnacle failure is non-fatal — pipeline continues with self-ref fallback.
                logger.warning("Pinnacle odds sync failed (non-fatal): %s", exc)
                combined_result[f"bookmaker_{bk_id}"] = {"status": "warn", "error": str(exc)}
            else:
                raise

    observability = _summarize_odds_sync_step(fixture_ids, combined_result, max_fixture_id_digits)
    return "success", {
        "fixture_ids_count": len(fixture_ids),
        "captured_at_utc": captured_at_utc,
        **scope_stats,
        **observability,
        **combined_result,
    }


PREFETCH_UPCOMING_DAYS = 7  # Capture odds for fixtures up to N days ahead


def _step_prefetch_upcoming_odds(operating_day_utc: str, dry_run: bool) -> Tuple[str, Dict[str, Any]]:
    """Prefetch odds for upcoming fixtures (next N days) to build historical odds data.

    Unlike sync_odds which only targets the operating day, this step captures
    pre-match odds for all scheduled fixtures in the upcoming window so we
    accumulate closing-line data for future model training and CLV analysis.
    """
    if dry_run:
        return "skipped", {"reason": "dry_run_no_prefetch_odds"}

    from backend.config import get_pipeline_league_ids

    op_date = date.fromisoformat(_normalize_date_iso(operating_day_utc))
    # Start from day after operating day (operating day already handled by sync_odds)
    start_date = op_date + timedelta(days=1)
    end_date = op_date + timedelta(days=PREFETCH_UPCOMING_DAYS)
    league_ids = get_pipeline_league_ids()

    with _connect_db() as conn:
        ensure_pipeline_runs_schema(conn)
        try:
            conn.execute("SELECT 1 FROM fixtures_results LIMIT 1")
        except sqlite3.OperationalError:
            return "skipped", {"reason": "fixtures_results_missing"}

        # Synthetic fixture_ids (>= 9_000_000_000_000) are skipped: upstream rejects them
        # (fixture_id_digits <= 10 constraint) and they only produce noise in prefetch.
        league_placeholders = ",".join("?" * len(league_ids))
        rows = conn.execute(
            f"""
            SELECT fixture_id, home_team, away_team, status
            FROM fixtures_results
            WHERE kickoff_utc >= ? AND kickoff_utc < ?
              AND league_id IN ({league_placeholders})
              AND UPPER(COALESCE(status, '')) IN ('NS', 'TBD', 'SCHED')
              AND fixture_id < 9000000000000
            ORDER BY kickoff_utc ASC
            """,
            [
                start_date.isoformat(),
                (end_date + timedelta(days=1)).isoformat(),
                *league_ids,
            ],
        ).fetchall()

    if not rows:
        return "skipped", {
            "reason": "no_upcoming_fixtures",
            "window": f"{start_date.isoformat()} to {end_date.isoformat()}",
        }

    fixture_ids = [int(r["fixture_id"]) for r in rows]
    fixture_teams = {
        int(r["fixture_id"]): (
            str(r["home_team"]).strip() if r["home_team"] else None,
            str(r["away_team"]).strip() if r["away_team"] else None,
        )
        for r in rows
    }

    captured_at_utc = _utc_now_z()
    allowed_market_ids = tuple(int(m) for m in TARGET_MARKET_IDS)
    combined_result: Dict[str, Any] = {}
    max_fixture_id_digits = _odds_sync_max_fixture_id_digits()

    for bk_id in ALLOWED_SYNC_BOOKMAKER_IDS:
        try:
            with _connect_db() as conn:
                odds_snapshots_service.ensure_odds_snapshots_schema(conn)
                result = odds_snapshots_service.sync_odds_for_fixture_ids(
                    conn=conn,
                    fixture_ids=fixture_ids,
                    fetch_fixture_odds=lambda fixture_id, _bk=bk_id: unified_data_source.get_prematch_odds(
                        int(fixture_id),
                        bookmaker_id=int(_bk),
                    ),
                    source=compute_signals.SOURCE_ACTIVE,
                    captured_at_utc=captured_at_utc,
                    is_closing=False,
                    fixture_teams_by_id=fixture_teams,
                    allowed_bookmaker_ids=(int(bk_id),),
                    allowed_market_ids=allowed_market_ids,
                    max_fixture_id_digits=max_fixture_id_digits,
                )
                conn.commit()
            bookmaker_status = _odds_sync_bookmaker_status(result)
            if bookmaker_status == RUN_STATUS_WARNING:
                logger.warning(
                    "Prefetch odds bookmaker=%s degraded: requested=%s eligible=%s incompatible=%s remote_errors=%s local_errors=%s",
                    bk_id,
                    result.get("requested", 0),
                    result.get("eligible", 0),
                    result.get("incompatible_fixture_ids_count", 0),
                    result.get("remote_error_count", 0),
                    result.get("local_error_count", 0),
                )
            combined_result[f"bookmaker_{bk_id}"] = {"status": bookmaker_status, **result}
        except Exception as exc:  # noqa: BLE001
            logger.warning("Prefetch odds bookmaker %d failed (non-fatal): %s", bk_id, exc)
            combined_result[f"bookmaker_{bk_id}"] = {"status": "warn", "error": str(exc)}

    observability = _summarize_odds_sync_step(fixture_ids, combined_result, max_fixture_id_digits)
    return "success", {
        "fixture_ids_count": len(fixture_ids),
        "window": f"{start_date.isoformat()} to {end_date.isoformat()}",
        "captured_at_utc": captured_at_utc,
        **observability,
        **combined_result,
    }


def _step_capture_betfair_odds(dry_run: bool) -> Tuple[str, Dict[str, Any]]:
    """Non-fatal step: capture Betfair Exchange odds for upcoming fixtures.

    Requires BETFAIR_APP_KEY env var.  If not configured, skips silently.
    Failures are non-fatal — the pipeline continues with 1xBet/Pinnacle odds.
    """
    if dry_run:
        return "skipped", {"reason": "dry_run_skip_betfair"}

    app_key = os.getenv("BETFAIR_APP_KEY", "").strip()
    if not app_key:
        return "skipped", {"reason": "betfair_not_configured"}

    try:
        from backend.services.betfair_client import (
            discover_competition_mapping,
            fetch_prematch_odds,
            logout,
            persist_betfair_odds,
        )

        from backend.config import get_pipeline_league_ids

        league_ids = get_pipeline_league_ids()
        discover_competition_mapping(league_ids=league_ids)

        odds = fetch_prematch_odds(league_ids=league_ids, hours_ahead=48)
        if not odds:
            logout()
            return "success", {"betfair_rows_fetched": 0, "reason": "no_odds_available"}

        captured_at = _utc_now_z()
        with _connect_db() as conn:
            odds_snapshots_service.ensure_odds_snapshots_schema(conn)
            result = persist_betfair_odds(conn, odds, captured_at)

        logout()
        return "success", result
    except Exception as exc:
        logger.warning("Betfair odds capture failed (non-fatal): %s", exc)
        try:
            from backend.services.betfair_client import logout
            logout()
        except Exception:
            pass
        return "warning", {"error": str(exc), "reason": "betfair_capture_failed"}


def _step_compute_signals(operating_day_utc: str, dry_run: bool) -> Tuple[str, Dict[str, Any]]:
    if dry_run:
        return "skipped", {"reason": "dry_run_no_signal_compute"}

    from backend.config import get_pipeline_league_ids
    from backend.league_registry import resolve_season
    league_ids = get_pipeline_league_ids()
    ref_date_obj = date.fromisoformat(_normalize_date_iso(operating_day_utc))
    per_league: Dict[int, Dict[str, Any]] = {}
    total_upserted = 0

    with _connect_db() as conn:
        for league_id in league_ids:
            season = resolve_season(league_id, reference_date=ref_date_obj)
            summary = compute_signals.compute_and_upsert(
                conn=conn,
                snapshot_date=_normalize_date_iso(operating_day_utc),
                league_id=league_id,
                season=season,
                exec_book_ids=tuple(int(x) for x in EXEC_BOOKMAKER_IDS),
                source=compute_signals.SOURCE_ACTIVE,
            )
            per_league[league_id] = summary
            per_league[league_id]["season"] = season
            total_upserted += summary.get("rows_upserted", 0)

    return "success", {
        "league_ids": league_ids,
        "total_rows_upserted": total_upserted,
        "per_league": per_league,
    }


def _step_pick_paper_bets(operating_day_utc: str, dry_run: bool) -> Tuple[str, Dict[str, Any]]:
    if dry_run:
        return "skipped", {"reason": "dry_run_no_pick_insert"}
    with _connect_db() as conn:
        ensure_paper_bets_schema(conn)
        summary = pick_paper_bets(
            conn=conn,
            snapshot_date=_normalize_date_iso(operating_day_utc),
            market_id=None,        # All active markets; M31 excluded via PICK_EXCLUDED_MARKET_IDS
            min_edge=0.03,         # 3% edge minimum
            min_ev=0.02,           # 2% EV minimum
            only_complete_baseline=True,
            include_incomplete=False,
            limit=15,              # Max 15 picks per day (was 10, increased for 3 markets)
            min_odds=1.40,         # Avoid low-margin favorites
            max_odds=5.0,          # Avoid long-shots
            max_bets_per_fixture=1,
        )
    return "success", summary


def _json_safe(value: Any) -> Any:
    """Best-effort conversion of a step-summary payload to JSON-safe primitives.

    ``sqlite3.Row``, ``datetime``, sets, and arbitrary objects are coerced via
    ``str``. This guarantees that ``json.dumps`` downstream never raises and
    the pipeline's step summaries land in ``pipeline_runs.summary_json``.
    """
    try:
        return json.loads(json.dumps(value, default=str))
    except Exception:  # noqa: BLE001
        return {"unserializable": str(value)}


def _step_sync_results_dry_run() -> Tuple[str, Dict[str, Any]]:
    """Non-fatal dry-run preview: failures degrade to warning, never abort the pipeline."""
    import traceback

    from backend.routers import papertrade as papertrade_router

    try:
        summary = papertrade_router.papertrade_sync_results(payload=None, dry_run=True)
        return "success", _json_safe(summary)
    except Exception as exc:
        tb = traceback.format_exc()
        logger.warning("sync_results_dry_run failed (non-fatal): %s\n%s", exc, tb)
        return "warning", {
            "error": str(exc),
            "error_type": type(exc).__name__,
            "traceback": tb.splitlines()[-10:],
            "reason": "dry_run_preview_failed",
        }


def _step_sync_results_commit(dry_run: bool) -> Tuple[str, Dict[str, Any]]:
    if dry_run:
        return "skipped", {"reason": "dry_run_skip_sync_results_commit"}
    import traceback

    from backend.routers import papertrade as papertrade_router

    try:
        summary = papertrade_router.papertrade_sync_results(payload=None, dry_run=False)
        return "success", _json_safe(summary)
    except Exception as exc:
        tb = traceback.format_exc()
        logger.warning("sync_results_commit failed (non-fatal): %s\n%s", exc, tb)
        return "warning", {
            "error": str(exc),
            "error_type": type(exc).__name__,
            "traceback": tb.splitlines()[-10:],
            "reason": "commit_failed",
        }


def _step_ingest_fixture_statistics(dry_run: bool) -> Tuple[str, Dict[str, Any]]:
    """Ingest match statistics for FT fixtures missing from fixture_statistics."""
    if dry_run:
        return "skipped", {"reason": "dry_run_skip_fixture_statistics"}

    max_api_calls = int(os.getenv("FIXTURE_STATS_MAX_API_CALLS", "20"))
    db_path = normalize_sqlite_path(database.DATABASE_PATH)

    with sqlite3.connect(db_path) as conn:
        fixture_statistics_service.ensure_fixture_statistics_schema(conn)
        ensure_paper_bets_schema(conn)
        conn.commit()

        # Get FT fixture IDs (last 7 days only — not a full backfill).
        conn.row_factory = sqlite3.Row
        ft_rows = conn.execute(
            "SELECT fixture_id FROM fixtures_results "
            "WHERE UPPER(COALESCE(status, '')) = 'FT' "
            "AND kickoff_utc >= date('now', '-7 days')"
        ).fetchall()
        ft_ids = [int(r["fixture_id"]) for r in ft_rows]

        priority_candidates = list_pending_stats_recovery_candidates(conn)
        priority_fixture_ids = get_fixture_ids_requiring_statistics_recovery(conn)
        priority_market_counts: Dict[str, int] = {}
        priority_missing_corners_fixture_ids: List[int] = []
        priority_missing_cards_fixture_ids: List[int] = []
        for candidate in priority_candidates:
            market_key = str(int(candidate["market_id"]))
            priority_market_counts[market_key] = priority_market_counts.get(market_key, 0) + 1
            blocked_reasons = {str(reason) for reason in candidate.get("blocked_reasons", [])}
            fixture_id = int(candidate["fixture_id"])
            if "missing_corners_stats" in blocked_reasons and fixture_id not in priority_missing_corners_fixture_ids:
                priority_missing_corners_fixture_ids.append(fixture_id)
            if "missing_cards_stats" in blocked_reasons and fixture_id not in priority_missing_cards_fixture_ids:
                priority_missing_cards_fixture_ids.append(fixture_id)

        missing_ids = fixture_statistics_service.get_fixture_ids_missing_statistics(conn, ft_ids)
        priority_set = set(priority_fixture_ids)
        ordered_candidates = [*priority_fixture_ids, *[fid for fid in missing_ids if fid not in priority_set]]
        to_process = ordered_candidates[:max_api_calls]
        priority_selected_fixture_ids = [fid for fid in to_process if fid in priority_set]
        priority_deferred_fixture_ids = [fid for fid in priority_fixture_ids if fid not in priority_selected_fixture_ids]

        api_calls = 0
        teams_upserted = 0
        errors = 0
        ingested_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        for fixture_id in to_process:
            try:
                cursor = conn.execute("SELECT home_team, away_team FROM fixtures_results WHERE fixture_id = ?", (fixture_id,))
                row = cursor.fetchone()
                if row:
                    from backend.services.free_tier_provider.team_mapper import get_api_team_id
                    home_api_id = get_api_team_id(row[0])
                    away_api_id = get_api_team_id(row[1])
                else:
                    home_api_id = None
                    away_api_id = None

                response = unified_data_source.get_fixture_statistics(
                    fixture_id=fixture_id,
                    home_api_id=home_api_id,
                    away_api_id=away_api_id
                )
                api_calls += 1
                if response:
                    count = fixture_statistics_service.ingest_statistics_for_fixture(
                        conn, fixture_id=fixture_id, api_response=response,
                        ingested_at_utc=ingested_at,
                    )
                    teams_upserted += count
                    conn.commit()
            except Exception as exc:
                logger.warning("fixture_statistics ingest failed fixture_id=%s: %s", fixture_id, exc)
                errors += 1

        remaining_priority_fixture_ids = [
            fid for fid in get_fixture_ids_requiring_statistics_recovery(conn) if fid in set(priority_fixture_ids)
        ]

    step_status = "warning" if priority_deferred_fixture_ids or remaining_priority_fixture_ids else "success"
    return step_status, {
        "ft_fixtures": len(ft_ids),
        "missing": len(missing_ids),
        "processed": len(to_process),
        "api_calls": api_calls,
        "teams_upserted": teams_upserted,
        "errors": errors,
        "priority_pending_stats_candidates": len(priority_candidates),
        "priority_fixture_ids": priority_fixture_ids,
        "priority_fixture_ids_selected": priority_selected_fixture_ids,
        "priority_fixture_ids_deferred": priority_deferred_fixture_ids,
        "priority_market_counts": priority_market_counts,
        "priority_missing_corners_fixture_ids": priority_missing_corners_fixture_ids,
        "priority_missing_cards_fixture_ids": priority_missing_cards_fixture_ids,
        "remaining_priority_fixture_ids": remaining_priority_fixture_ids,
    }


def _step_settle_paper_bets(dry_run: bool) -> Tuple[str, Dict[str, Any]]:
    if dry_run:
        return "skipped", {"reason": "dry_run_skip_settle"}
    import traceback

    from backend.routers import papertrade as papertrade_router

    try:
        summary = papertrade_router.papertrade_settle()
        return "success", _json_safe(summary)
    except Exception as exc:
        tb = traceback.format_exc()
        logger.warning("settle_paper_bets failed (non-fatal): %s\n%s", exc, tb)
        return "warning", {
            "error": str(exc),
            "error_type": type(exc).__name__,
            "traceback": tb.splitlines()[-10:],
            "reason": "settle_failed",
        }


def _step_capture_clv(dry_run: bool) -> Tuple[str, Dict[str, Any]]:
    """Post-settle CLV backfill: captures closing odds for any bet still missing them."""
    if dry_run:
        return "skipped", {"reason": "dry_run_skip_clv"}
    import traceback

    db_path = normalize_sqlite_path(
        os.getenv("DATABASE_PATH", database.DATABASE_PATH)
    )
    try:
        with sqlite3.connect(db_path, check_same_thread=False) as conn:
            from scripts.papertrade_value_signals import (
                capture_closing_odds,
                ensure_paper_bets_schema,
            )
            ensure_paper_bets_schema(conn)
            updated = capture_closing_odds(conn)
        return "success", {"clv_backfilled": int(updated)}
    except Exception as exc:
        tb = traceback.format_exc()
        logger.warning("capture_clv failed (non-fatal): %s\n%s", exc, tb)
        return "warning", {
            "error": str(exc),
            "error_type": type(exc).__name__,
            "traceback": tb.splitlines()[-10:],
            "reason": "clv_capture_failed",
        }


def _step_check_calibration(dry_run: bool) -> Tuple[str, Dict[str, Any]]:
    """Non-blocking step: check model calibration drift per league and globally."""
    if dry_run:
        return "skipped", {"reason": "dry_run_skip_calibration_check"}
    try:
        from backend.config import get_pipeline_league_ids
        db_path = normalize_sqlite_path(
            os.getenv("DATABASE_PATH", database.DATABASE_PATH)
        )
        any_drift = False
        per_league_details: Dict[str, Any] = {}

        with sqlite3.connect(db_path, check_same_thread=False) as conn:
            # Global check (all leagues combined)
            alert_payload = pipeline_alerts_service.check_calibration_drift(conn)
            if alert_payload is not None:
                any_drift = True
                per_league_details["global"] = alert_payload.get("details", {})
                logger.warning("Calibration drift (global): %s", alert_payload.get("message", ""))

            # Per-league checks
            for lid in get_pipeline_league_ids():
                league_alert = pipeline_alerts_service.check_calibration_drift(conn, league_id=lid)
                if league_alert is not None:
                    any_drift = True
                    per_league_details[f"league_{lid}"] = league_alert.get("details", {})
                    logger.warning("Calibration drift league=%s: %s", lid, league_alert.get("message", ""))

        # If drift detected, attempt online recalibration per league+market.
        recal_results: Dict[str, Any] = {}
        if any_drift:
            try:
                from backend.ml.b3.recalibration import recalibrate_from_settled
                from backend.papertrade_scope import TARGET_MARKET_IDS
                import joblib
                artifact_dir = os.getenv("PAPERTRADE_B3_ARTIFACT_DIR", "ml_model/artifacts/b3")
                any_fitted = False
                with sqlite3.connect(db_path, check_same_thread=False) as conn2:
                    for lid in get_pipeline_league_ids():
                        for mid in TARGET_MARKET_IDS:
                            result = recalibrate_from_settled(conn2, league_id=lid, market_id=mid)
                            key = f"league_{lid}_market_{mid}"
                            recal_results[key] = {
                                "status": result["status"],
                                "n_samples": result.get("n_samples", 0),
                            }
                            if result["status"] == "fitted":
                                any_fitted = True
                                path = os.path.join(artifact_dir, f"recalibrator_league_{lid}_market_{mid}.joblib")
                                os.makedirs(artifact_dir, exist_ok=True)
                                joblib.dump(result["calibrator"], path)
                                logger.info("Saved recalibrator: %s (%d samples)", path, result["n_samples"])
                if any_fitted:
                    from backend.services.value_report_service import clear_recalibrator_cache
                    clear_recalibrator_cache()
            except Exception as recal_exc:
                logger.warning("Recalibration failed (non-fatal): %s", recal_exc)
                recal_results["error"] = str(recal_exc)

        return "success", {
            "calibration_drift": any_drift,
            "details": per_league_details,
            "recalibration": recal_results if recal_results else None,
        }
    except Exception as exc:
        import traceback

        tb = traceback.format_exc()
        logger.warning("Calibration check failed (non-fatal): %s\n%s", exc, tb)
        return "success", {
            "calibration_drift": None,
            "error": str(exc),
            "error_type": type(exc).__name__,
            "traceback": tb.splitlines()[-10:],
        }


def _parse_scheduler_time_utc(value: str) -> dt_time:
    """Parse a single ``HH:MM`` token into a :class:`datetime.time`."""
    raw = str(value or "").strip()
    if not raw:
        raise ValueError("PIPELINE_SCHEDULER_TIME_UTC must not be empty.")
    hour_str, minute_str = raw.split(":", 1)
    hour = int(hour_str)
    minute = int(minute_str)
    if hour < 0 or hour > 23 or minute < 0 or minute > 59:
        raise ValueError("PIPELINE_SCHEDULER_TIME_UTC must use HH:MM in UTC (24h format).")
    return dt_time(hour=hour, minute=minute)


def _parse_scheduler_times_utc() -> List[dt_time]:
    """Return the list of daily scheduled times from env vars.

    Resolution order (first non-empty wins):
      1. ``PIPELINE_SCHEDULER_TIMES_UTC``  – comma-separated ``HH:MM`` list
      2. ``PIPELINE_SCHEDULER_TIME_UTC``   – single ``HH:MM`` (backward compat)
      3. Fallback: ``["03:15"]``

    Duplicate times are silently removed, order is preserved.
    """
    raw_multi = os.getenv("PIPELINE_SCHEDULER_TIMES_UTC", "").strip()
    if raw_multi:
        tokens = [t.strip() for t in raw_multi.split(",") if t.strip()]
    else:
        raw_single = os.getenv("PIPELINE_SCHEDULER_TIME_UTC", "03:15").strip()
        tokens = [raw_single] if raw_single else ["03:15"]

    seen: set[tuple[int, int]] = set()
    times: List[dt_time] = []
    for token in tokens:
        parsed = _parse_scheduler_time_utc(token)
        key = (parsed.hour, parsed.minute)
        if key not in seen:
            seen.add(key)
            times.append(parsed)
    if not times:
        times.append(_parse_scheduler_time_utc("03:15"))
    return times


_DEFAULT_RETENTION_DAYS = 90


def cleanup_old_data(retention_days: int | None = None) -> Dict[str, int]:
    """Delete old pipeline_runs, pipeline_alert_events, and expired api_cache entries.

    Only removes completed pipeline_runs (never pending/running).
    Returns a dict with the number of rows deleted per table.
    """
    days = retention_days or int(os.getenv("PIPELINE_RETENTION_DAYS", str(_DEFAULT_RETENTION_DAYS)))
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    now_utc = datetime.now(timezone.utc).isoformat()
    deleted: Dict[str, int] = {}

    db_path = normalize_sqlite_path(database.DATABASE_PATH)
    with sqlite3.connect(db_path) as conn:
        for table, col, cutoff_val in [
            ("pipeline_runs", "created_at_utc", cutoff),
            ("pipeline_alert_events", "sent_at_utc", cutoff),
            ("api_cache", "expires_at_utc", now_utc),
        ]:
            try:
                where = f"{col} < ?"
                if table == "pipeline_runs":
                    where += " AND status IN ('success', 'warning', 'failed')"
                cur = conn.execute(f'DELETE FROM "{table}" WHERE {where}', (cutoff_val,))  # noqa: S608
                deleted[table] = cur.rowcount
            except sqlite3.OperationalError:
                # Table may not exist yet (created lazily)
                deleted[table] = 0

    logger.info("cleanup_old_data retention_days=%d deleted=%s", days, deleted)
    return deleted


def is_pipeline_scheduler_enabled() -> bool:
    raw = os.getenv("PIPELINE_SCHEDULER_ENABLED", "false")
    return str(raw).strip().lower() == "true"


def scheduler_status() -> Dict[str, Any]:
    with _SCHEDULER_LOCK:
        scheduler = _SCHEDULER
        running = scheduler is not None and bool(getattr(scheduler, "running", False))
        next_run_utc = None
        scheduled_times_utc: List[str] = []
        if running:
            jobs = scheduler.get_jobs()
            next_runs: List[datetime] = []
            for job in jobs:
                if job.id.startswith("daily_pipeline_"):
                    if job.next_run_time is not None:
                        next_runs.append(job.next_run_time.astimezone(timezone.utc))
            if next_runs:
                next_runs.sort()
                next_run_utc = next_runs[0].isoformat().replace("+00:00", "Z")
                scheduled_times_utc = [
                    t.strftime("%H:%M") for t in next_runs
                ]
    return {
        "enabled": is_pipeline_scheduler_enabled(),
        "running": running,
        "next_run_utc": next_run_utc,
        "scheduled_times_utc": scheduled_times_utc,
    }


def start_pipeline_scheduler() -> None:
    global _SCHEDULER
    if not is_pipeline_scheduler_enabled():
        logger.info("Pipeline scheduler disabled by PIPELINE_SCHEDULER_ENABLED=false")
        return

    scheduled_times = _parse_scheduler_times_utc()

    with _SCHEDULER_LOCK:
        if _SCHEDULER is not None and bool(getattr(_SCHEDULER, "running", False)):
            logger.info("Pipeline scheduler is already running.")
            return

        scheduler = BackgroundScheduler(timezone="UTC")
        # First scheduled time = full pipeline, subsequent times = settle-only
        for idx, parsed_time in enumerate(scheduled_times):
            is_settle_only = idx > 0
            job_id = f"daily_pipeline_operating_run_{idx}"
            scheduler.add_job(
                _enqueue_scheduled_run,
                trigger="cron",
                hour=parsed_time.hour,
                minute=parsed_time.minute,
                id=job_id,
                replace_existing=True,
                coalesce=True,
                max_instances=1,
                kwargs={"settle_only": is_settle_only},
            )
        scheduler.start()
        _SCHEDULER = scheduler
    modes = []
    for idx, t in enumerate(scheduled_times):
        mode = "settle-only" if idx > 0 else "full"
        modes.append(f"{t.hour:02d}:{t.minute:02d} ({mode})")
    logger.info("Pipeline scheduler started (UTC %s).", ", ".join(modes))


def stop_pipeline_scheduler() -> None:
    global _SCHEDULER
    with _SCHEDULER_LOCK:
        scheduler = _SCHEDULER
        _SCHEDULER = None
    if scheduler is not None:
        try:
            scheduler.shutdown(wait=False)
        except Exception:  # noqa: BLE001
            logger.exception("Failed stopping pipeline scheduler.")


def _enqueue_scheduled_run(settle_only: bool = False) -> None:
    operating_day = _utc_now().date().isoformat()
    try:
        run = enqueue_pipeline_run(
            operating_day_utc=operating_day,
            dry_run=False,
            requested_by="scheduler",
            trigger_source=RUN_SOURCE_SCHEDULER,
            settle_only=settle_only,
            force=False,
        )
        logger.info(
            "Scheduled pipeline run enqueued run_id=%s operating_day_utc=%s reused=%s",
            run["id"],
            run["operating_day_utc"],
            bool(run.get("reused", False)),
        )
    except Exception:  # noqa: BLE001
        logger.exception("Failed enqueuing scheduled pipeline run for operating_day_utc=%s", operating_day)


def wait_until_idle(timeout_seconds: float = 15.0) -> bool:
    deadline = time.monotonic() + max(0.1, float(timeout_seconds))
    while time.monotonic() < deadline:
        with _connect_db() as conn:
            ensure_pipeline_runs_schema(conn)
            active_count = int(
                conn.execute(
                    """
                    SELECT COUNT(*)
                    FROM pipeline_runs
                    WHERE status IN (?, ?)
                    """,
                    (RUN_STATUS_PENDING, RUN_STATUS_RUNNING),
                ).fetchone()[0]
                or 0
            )
        with _WORKER_STATE_LOCK:
            worker_alive = _WORKER_THREAD is not None and _WORKER_THREAD.is_alive()
        if active_count == 0 and not worker_alive:
            return True
        time.sleep(0.05)
    return False


def _dispatch_operational_alert_after_run(*, run_id: int) -> None:
    try:
        thresholds = pipeline_alerts_service.load_thresholds()
        observability = collect_pipeline_observability(
            stale_after_minutes=int(thresholds.stale_after_minutes),
        )
        dispatch_result = pipeline_alerts_service.dispatch_operational_alert(observability)
        logger.info(
            "Pipeline alert dispatch run_id=%s enabled=%s sent=%s reason=%s alerts=%s channels=%s",
            run_id,
            bool(dispatch_result.get("enabled", False)),
            bool(dispatch_result.get("sent", False)),
            dispatch_result.get("reason"),
            dispatch_result.get("alerts"),
            dispatch_result.get("channels"),
        )
    except Exception:  # noqa: BLE001
        logger.exception("Pipeline alert dispatch failed run_id=%s", run_id)


def _failed_runs_streak(conn: sqlite3.Connection) -> int:
    rows = conn.execute(
        """
        SELECT status
        FROM pipeline_runs
        ORDER BY id DESC
        LIMIT 200
        """
    ).fetchall()
    streak = 0
    for row in rows:
        if str(row["status"]).strip().lower() == RUN_STATUS_FAILED:
            streak += 1
            continue
        break
    return streak


def collect_pipeline_observability(*, stale_after_minutes: int = 180) -> Dict[str, Any]:
    now_utc = _utc_now()
    operating_day_utc = now_utc.date().isoformat()
    latest_run = None
    stale_data = True
    stale_reference_utc: Optional[str] = None
    no_matches_today = True
    matches_today = 0
    failed_runs_streak = 0

    with _connect_db() as conn:
        ensure_pipeline_runs_schema(conn)
        row = conn.execute(
            """
            SELECT *
            FROM pipeline_runs
            ORDER BY id DESC
            LIMIT 1
            """
        ).fetchone()
        if row is not None:
            latest_run = _run_row_to_dict(row)
        failed_runs_streak = _failed_runs_streak(conn)

        try:
            stale_row = conn.execute(
                "SELECT MAX(updated_at_utc) AS updated_at_utc FROM fixtures_results",
            ).fetchone()
            raw_updated = stale_row["updated_at_utc"] if stale_row is not None else None
            parsed_updated = _parse_iso_datetime(raw_updated)
            if parsed_updated is not None:
                stale_reference_utc = parsed_updated.replace(microsecond=0).isoformat().replace("+00:00", "Z")
                stale_data = (now_utc - parsed_updated) > timedelta(minutes=max(1, int(stale_after_minutes)))
            else:
                stale_data = True
        except sqlite3.OperationalError:
            stale_data = True

        day_start = datetime.combine(now_utc.date(), datetime.min.time())
        day_end = day_start + timedelta(days=1)
        try:
            matches_today = int(
                conn.execute(
                    """
                    SELECT COUNT(*)
                    FROM partidos
                    WHERE fecha IS NOT NULL
                      AND fecha >= ?
                      AND fecha < ?
                    """,
                    (day_start, day_end),
                ).fetchone()[0]
                or 0
            )
            no_matches_today = matches_today == 0
        except sqlite3.OperationalError:
            matches_today = 0
            no_matches_today = True

    latest_failed = bool(latest_run and latest_run.get("status") == RUN_STATUS_FAILED)
    latest_warning = bool(latest_run and latest_run.get("status") == RUN_STATUS_WARNING)
    alerts: List[str] = []
    if latest_failed:
        alerts.append("latest_run_failed")
    if latest_warning:
        alerts.append("latest_run_warning")
    if stale_data:
        alerts.append("stale_fixtures_results")
    if no_matches_today:
        alerts.append("no_matches_for_operating_day")

    return {
        "timestamp_utc": _utc_now_z(),
        "operating_day_utc": operating_day_utc,
        "latest_run": latest_run,
        "stale_fixtures_results": {
            "is_stale": stale_data,
            "threshold_minutes": int(stale_after_minutes),
            "last_updated_at_utc": stale_reference_utc,
        },
        "matches_for_operating_day": int(matches_today),
        "no_matches_for_operating_day": bool(no_matches_today),
        "failed_runs_streak": int(failed_runs_streak),
        "failed_last_run": latest_failed,
        "warning_last_run": latest_warning,
        "alerts": alerts,
    }
