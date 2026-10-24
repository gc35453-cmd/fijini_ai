from __future__ import annotations

from datetime import datetime, timezone
import logging
import os
import sqlite3
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator, model_validator

from backend import database, schemas
from backend.deps.auth import get_current_user, require_admin
from backend.config import DATA_SOURCE_MODE
from backend.papertrade_scope import ALLOWED_SYNC_BOOKMAKER_IDS, REF_BOOKMAKER_ID, TARGET_BOOKMAKER_ID, TARGET_MARKET_IDS
from backend.services import api_football_service
from backend.services import odds_snapshots_service
from backend.services import unified_data_source
from backend.services.odds_snapshots_service import ensure_odds_snapshots_schema, sync_odds_for_fixture_ids
from backend.services.sqlite_path import normalize_sqlite_path
from backend.services.value_report_service import build_value_report
from scripts.papertrade_value_signals import (
    FINAL_STATUSES,
    capture_closing_odds,
    ensure_bankroll_schema,
    ensure_fixtures_results_integrity,
    ensure_paper_bets_schema,
    fetch_overall_metrics,
    get_current_bankroll_eur,
    get_latest_snapshot_date,
    is_final_status,
    pick_paper_bets,
    record_bankroll_event,
    settle_pending_bets,
)

router = APIRouter(
    prefix="/papertrade",
    tags=["Papertrade"],
    dependencies=[Depends(get_current_user)],
)
logger = logging.getLogger(__name__)


def _get_database_path() -> str:
    return os.getenv("DATABASE_PATH", database.DATABASE_PATH)


def _utc_now_z() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _fixtures_results_columns(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute("PRAGMA table_info(fixtures_results)").fetchall()
    return {str(row[1]) for row in rows}


def _table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    row = conn.execute(
        """
        SELECT 1
        FROM sqlite_master
        WHERE type = 'table' AND name = ?
        """,
        (str(table_name),),
    ).fetchone()
    return row is not None


def _load_fixture_teams_by_id(
    conn: sqlite3.Connection,
    fixture_ids: List[int],
) -> Dict[int, tuple[Optional[str], Optional[str]]]:
    normalized_ids = sorted({int(fixture_id) for fixture_id in fixture_ids if int(fixture_id) > 0})
    if not normalized_ids:
        return {}

    placeholders = ", ".join("?" for _ in normalized_ids)
    try:
        rows = conn.execute(
            f"""
            SELECT fixture_id, home_team, away_team
            FROM fixtures_results
            WHERE fixture_id IN ({placeholders})
            """,
            normalized_ids,
        ).fetchall()
    except sqlite3.OperationalError as exc:
        message = str(exc).lower()
        if "no such table" in message and "fixtures_results" in message:
            return {}
        raise

    return {
        int(row[0]): (
            str(row[1]).strip() if row[1] is not None else None,
            str(row[2]).strip() if row[2] is not None else None,
        )
        for row in rows
    }


def _extract_fixture_id(item: Dict[str, Any]) -> Optional[int]:
    try:
        fixture = item.get("fixture", {}) if isinstance(item, dict) else {}
        raw = fixture.get("id")
        return int(raw) if raw is not None else None
    except (TypeError, ValueError):
        return None


def _extract_fixture_status(item: Dict[str, Any]) -> Optional[str]:
    if not isinstance(item, dict):
        return None
    status = item.get("fixture", {}).get("status", {}).get("short")
    if status is None:
        status = item.get("status")
    if status is None:
        return None
    normalized = str(status).strip().upper()
    return normalized if normalized else None


def _extract_fixture_goals(item: Dict[str, Any]) -> tuple[Optional[int], Optional[int]]:
    if not isinstance(item, dict):
        return None, None
    goals = item.get("goals", {})
    goals_home_raw = goals.get("home") if isinstance(goals, dict) else None
    goals_away_raw = goals.get("away") if isinstance(goals, dict) else None

    goals_home: Optional[int] = None
    goals_away: Optional[int] = None

    try:
        if goals_home_raw is not None:
            goals_home = int(goals_home_raw)
    except (TypeError, ValueError):
        goals_home = None
    try:
        if goals_away_raw is not None:
            goals_away = int(goals_away_raw)
    except (TypeError, ValueError):
        goals_away = None

    return goals_home, goals_away


def _extract_fixture_kickoff_utc(item: Dict[str, Any]) -> Optional[str]:
    if not isinstance(item, dict):
        return None
    fixture = item.get("fixture", {})
    if not isinstance(fixture, dict):
        return None
    raw = fixture.get("date")
    if raw is None:
        return None
    kickoff = str(raw).strip()
    return kickoff if kickoff else None


class PickRequest(BaseModel):
    snapshot_date: Optional[str] = None
    market_id: Optional[int] = None
    min_edge: float = Field(default=0.03, ge=0.0, le=0.5)
    min_ev: float = Field(default=0.02, ge=0.0, le=0.5)
    only_complete_baseline: bool = True
    include_incomplete: bool = False
    limit: int = Field(default=10, ge=1, le=1000)
    min_odds: float = Field(default=1.10, ge=1.01)
    max_odds: float = Field(default=8.0, ge=1.01)
    max_bets_per_fixture: int = Field(default=1, ge=0)


class FixtureResultUpsertItem(BaseModel):
    fixture_id: int = Field(..., gt=0)
    status: str = Field(..., min_length=1)
    goals_home: Optional[int] = Field(default=None, ge=0)
    goals_away: Optional[int] = Field(default=None, ge=0)
    kickoff_utc: Optional[str] = None

    @field_validator("status")
    @classmethod
    def normalize_status(cls, value: str) -> str:
        normalized = value.strip().upper()
        if not normalized:
            raise ValueError("status must be a non-empty string")
        return normalized

    @field_validator("kickoff_utc")
    @classmethod
    def validate_kickoff_utc(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None

        kickoff = value.strip()
        if not kickoff:
            raise ValueError("kickoff_utc must be an ISO-8601 string or null")

        try:
            datetime.fromisoformat(kickoff.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("kickoff_utc must be an ISO-8601 string or null") from exc

        return kickoff

    @model_validator(mode="after")
    def validate_goals_for_ft_status(self) -> "FixtureResultUpsertItem":
        if is_final_status(self.status) and (self.goals_home is None or self.goals_away is None):
            final_statuses = ", ".join(sorted({str(status).strip().upper() for status in FINAL_STATUSES if str(status).strip()}))
            raise ValueError(
                f"goals_home and goals_away are required when status is final ({final_statuses})"
            )
        return self


class FixturesResultsUpsertRequest(BaseModel):
    items: List[FixtureResultUpsertItem] = Field(..., min_length=1)


class FixturesResultsUpsertResponse(BaseModel):
    upserted: int = Field(..., ge=0)


class SyncResultsRequest(BaseModel):
    fixture_ids: Optional[List[int]] = None

    @field_validator("fixture_ids")
    @classmethod
    def normalize_fixture_ids(cls, value: Optional[List[int]]) -> Optional[List[int]]:
        if value is None:
            return None

        out: List[int] = []
        seen: set[int] = set()
        for raw in value:
            fixture_id = int(raw)
            if fixture_id <= 0:
                raise ValueError("fixture_ids must contain positive integers")
            if fixture_id in seen:
                continue
            seen.add(fixture_id)
            out.append(fixture_id)
        return out


class SyncOddsRequest(BaseModel):
    fixture_ids: List[int] = Field(..., min_length=1, max_length=200)
    bookmaker_id: int = Field(default=TARGET_BOOKMAKER_ID, ge=1)
    captured_at_utc: Optional[str] = None
    is_closing: bool = False
    source: str = DATA_SOURCE_MODE

    @field_validator("fixture_ids")
    @classmethod
    def normalize_fixture_ids(cls, value: List[int]) -> List[int]:
        out: List[int] = []
        seen: set[int] = set()
        for raw in value:
            fixture_id = int(raw)
            if fixture_id <= 0:
                raise ValueError("fixture_ids must contain positive integers")
            if fixture_id in seen:
                continue
            seen.add(fixture_id)
            out.append(fixture_id)
        return sorted(out)

    @field_validator("captured_at_utc")
    @classmethod
    def validate_captured_at_utc(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None

        captured_at = value.strip()
        if not captured_at:
            raise ValueError("captured_at_utc must be an ISO-8601 string or null")

        try:
            datetime.fromisoformat(captured_at.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("captured_at_utc must be an ISO-8601 string or null") from exc

        return captured_at

    @field_validator("source")
    @classmethod
    def validate_source(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("source must be a non-empty string")
        return normalized


@router.post("/pick", dependencies=[Depends(require_admin)])
def papertrade_pick(payload: PickRequest) -> Dict[str, Any]:
    db_path = _get_database_path()
    try:
        with sqlite3.connect(db_path) as conn:
            ensure_paper_bets_schema(conn)
            snapshot_date_used = payload.snapshot_date or get_latest_snapshot_date(conn)
            if not snapshot_date_used:
                raise HTTPException(
                    status_code=404,
                    detail="No snapshot_date found in prematch_value_signals.",
                )

            out = pick_paper_bets(
                conn=conn,
                snapshot_date=snapshot_date_used,
                market_id=payload.market_id,
                min_edge=payload.min_edge,
                min_ev=payload.min_ev,
                only_complete_baseline=payload.only_complete_baseline,
                include_incomplete=payload.include_incomplete,
                limit=payload.limit,
                min_odds=payload.min_odds,
                max_odds=payload.max_odds,
                max_bets_per_fixture=payload.max_bets_per_fixture,
            )
    except sqlite3.OperationalError as exc:
        logger.exception("Database error while picking paper bets")
        raise HTTPException(status_code=500, detail="Database error while picking paper bets") from exc
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Unexpected error while picking paper bets")
        raise HTTPException(status_code=500, detail="Unexpected error while picking paper bets") from exc

    return {
        "snapshot_date_used": snapshot_date_used,
        "candidates_seen": out["candidates_seen"],
        "skipped_incomplete": out["skipped_incomplete"],
        "skipped_correlated": out.get("skipped_correlated", 0),
        "picked_rows_inserted": out["picked_rows_inserted"],
        "skipped_existing": out["skipped_existing"],
        "skipped_active_exposure": out.get("skipped_active_exposure", 0),
    }


@router.post("/settle", dependencies=[Depends(require_admin)])
def papertrade_settle() -> Dict[str, Any]:
    db_path = _get_database_path()
    try:
        with sqlite3.connect(db_path) as conn:
            ensure_paper_bets_schema(conn)
            ensure_fixtures_results_integrity(conn)
            pending_before = conn.execute(
                "SELECT COUNT(*) FROM paper_bets WHERE result IS NULL"
            ).fetchone()[0]
            settle_pending_bets(conn)
            pending_after = conn.execute(
                "SELECT COUNT(*) FROM paper_bets WHERE result IS NULL"
            ).fetchone()[0]
            settled_count = max(0, int(pending_before) - int(pending_after))
    except sqlite3.OperationalError as exc:
        logger.exception("Database error while settling paper bets")
        raise HTTPException(status_code=500, detail="Database error while settling paper bets") from exc
    except Exception as exc:
        logger.exception("Unexpected error while settling paper bets")
        raise HTTPException(status_code=500, detail="Unexpected error while settling paper bets") from exc

    return {"settled_count": int(settled_count)}


@router.get("/pending")
def papertrade_pending(
    snapshot_date: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
) -> Dict[str, Any]:
    db_path = _get_database_path()
    try:
        with sqlite3.connect(db_path) as conn:
            conn.row_factory = sqlite3.Row
            ensure_paper_bets_schema(conn)

            snapshot_date_used = snapshot_date
            if not snapshot_date_used:
                latest_row = conn.execute(
                    """
                    SELECT MAX(snapshot_date) AS snapshot_date
                    FROM paper_bets
                    """
                ).fetchone()
                snapshot_date_used = (
                    str(latest_row["snapshot_date"])
                    if latest_row and latest_row["snapshot_date"] is not None
                    else None
                )

            if not snapshot_date_used:
                return {
                    "snapshot_date": None,
                    "pending_count": 0,
                    "fixture_count": 0,
                    "limit": int(limit),
                    "fixtures": [],
                }

            pending_count = int(
                conn.execute(
                    """
                    SELECT COUNT(*) AS n
                    FROM paper_bets
                    WHERE snapshot_date = ?
                      AND result IS NULL
                    """,
                    (str(snapshot_date_used),),
                ).fetchone()["n"]
                or 0
            )

            if pending_count == 0:
                return {
                    "snapshot_date": str(snapshot_date_used),
                    "pending_count": 0,
                    "fixture_count": 0,
                    "limit": int(limit),
                    "fixtures": [],
                }

            has_fixtures_results = _table_exists(conn, "fixtures_results")
            if has_fixtures_results:
                rows = conn.execute(
                    """
                    WITH pending_fixture_scope AS (
                        SELECT
                            pb.fixture_id,
                            COALESCE(fr.kickoff_utc, MAX(pb.kickoff_utc)) AS kickoff_utc,
                            fr.status AS status
                        FROM paper_bets pb
                        LEFT JOIN fixtures_results fr
                          ON fr.fixture_id = pb.fixture_id
                        WHERE pb.snapshot_date = ?
                          AND pb.result IS NULL
                        GROUP BY pb.fixture_id, fr.kickoff_utc, fr.status
                    ),
                    limited_fixture_scope AS (
                        SELECT fixture_id, kickoff_utc, status
                        FROM pending_fixture_scope
                        ORDER BY
                            (kickoff_utc IS NULL) ASC,
                            kickoff_utc ASC,
                            fixture_id ASC
                        LIMIT ?
                    )
                    SELECT
                        lf.fixture_id,
                        lf.kickoff_utc,
                        lf.status,
                        pb.market_id,
                        COUNT(*) AS market_count
                    FROM limited_fixture_scope lf
                    JOIN paper_bets pb
                      ON pb.fixture_id = lf.fixture_id
                    WHERE pb.snapshot_date = ?
                      AND pb.result IS NULL
                    GROUP BY
                        lf.fixture_id,
                        lf.kickoff_utc,
                        lf.status,
                        pb.market_id
                    ORDER BY
                        (lf.kickoff_utc IS NULL) ASC,
                        lf.kickoff_utc ASC,
                        lf.fixture_id ASC,
                        pb.market_id ASC
                    """,
                    (str(snapshot_date_used), int(limit), str(snapshot_date_used)),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    WITH pending_fixture_scope AS (
                        SELECT
                            pb.fixture_id,
                            MAX(pb.kickoff_utc) AS kickoff_utc
                        FROM paper_bets pb
                        WHERE pb.snapshot_date = ?
                          AND pb.result IS NULL
                        GROUP BY pb.fixture_id
                    ),
                    limited_fixture_scope AS (
                        SELECT fixture_id, kickoff_utc
                        FROM pending_fixture_scope
                        ORDER BY
                            (kickoff_utc IS NULL) ASC,
                            kickoff_utc ASC,
                            fixture_id ASC
                        LIMIT ?
                    )
                    SELECT
                        lf.fixture_id,
                        lf.kickoff_utc,
                        NULL AS status,
                        pb.market_id,
                        COUNT(*) AS market_count
                    FROM limited_fixture_scope lf
                    JOIN paper_bets pb
                      ON pb.fixture_id = lf.fixture_id
                    WHERE pb.snapshot_date = ?
                      AND pb.result IS NULL
                    GROUP BY
                        lf.fixture_id,
                        lf.kickoff_utc,
                        pb.market_id
                    ORDER BY
                        (lf.kickoff_utc IS NULL) ASC,
                        lf.kickoff_utc ASC,
                        lf.fixture_id ASC,
                        pb.market_id ASC
                    """,
                    (str(snapshot_date_used), int(limit), str(snapshot_date_used)),
                ).fetchall()
    except sqlite3.OperationalError as exc:
        logger.exception("Database error while reading pending paper bets")
        raise HTTPException(status_code=500, detail="Database error while reading pending paper bets") from exc
    except Exception as exc:
        logger.exception("Unexpected error while reading pending paper bets")
        raise HTTPException(status_code=500, detail="Unexpected error while reading pending paper bets") from exc

    fixtures_by_id: Dict[int, Dict[str, Any]] = {}
    fixture_order: List[int] = []
    for row in rows:
        fixture_id = int(row["fixture_id"])
        if fixture_id not in fixtures_by_id:
            fixtures_by_id[fixture_id] = {
                "fixture_id": fixture_id,
                "kickoff_utc": row["kickoff_utc"],
                "status": str(row["status"]).strip().upper() if row["status"] is not None else None,
                "counts_by_market_id": {},
                "pending_rows": 0,
            }
            fixture_order.append(fixture_id)

        market_id = int(row["market_id"])
        market_count = int(row["market_count"] or 0)
        fixtures_by_id[fixture_id]["counts_by_market_id"][str(market_id)] = market_count
        fixtures_by_id[fixture_id]["pending_rows"] += market_count

    fixtures = [fixtures_by_id[fixture_id] for fixture_id in fixture_order]
    return {
        "snapshot_date": str(snapshot_date_used),
        "pending_count": int(pending_count),
        "fixture_count": len(fixtures),
        "limit": int(limit),
        "fixtures": fixtures,
    }


@router.post(
    "/fixtures-results",
    response_model=FixturesResultsUpsertResponse,
    dependencies=[Depends(require_admin)],
)
def papertrade_upsert_fixtures_results(
    payload: FixturesResultsUpsertRequest,
) -> FixturesResultsUpsertResponse:
    db_path = _get_database_path()
    incoming_fixture_ids = [int(item.fixture_id) for item in payload.items]
    unique_fixture_ids = sorted(set(incoming_fixture_ids))

    try:
        with sqlite3.connect(db_path) as conn:
            ensure_fixtures_results_integrity(conn)
            placeholders = ", ".join("?" for _ in unique_fixture_ids)
            existing_rows = conn.execute(
                f"""
                SELECT fixture_id
                FROM fixtures_results
                WHERE fixture_id IN ({placeholders})
                """,
                unique_fixture_ids,
            ).fetchall()
            existing_fixture_ids = {int(row[0]) for row in existing_rows}
            missing_fixture_ids = [fid for fid in unique_fixture_ids if fid not in existing_fixture_ids]
            if missing_fixture_ids:
                raise HTTPException(
                    status_code=422,
                    detail={
                        "message": "Some fixture_ids were not found in fixtures_results.",
                        "missing_fixture_ids": missing_fixture_ids,
                    },
                )

            has_updated_at_utc = "updated_at_utc" in _fixtures_results_columns(conn)
            now_utc = _utc_now_z()

            def _effective_goals(item: FixtureResultUpsertItem) -> tuple[Optional[int], Optional[int]]:
                if is_final_status(item.status):
                    return item.goals_home, item.goals_away
                return None, None

            if has_updated_at_utc:
                rows = [
                    (
                        str(item.status).strip().upper(),
                        *_effective_goals(item),
                        item.kickoff_utc,
                        now_utc,
                        int(item.fixture_id),
                    )
                    for item in payload.items
                ]
                conn.executemany(
                    """
                    UPDATE fixtures_results
                    SET
                        status = ?,
                        goals_home = ?,
                        goals_away = ?,
                        kickoff_utc = COALESCE(?, kickoff_utc),
                        updated_at_utc = ?
                    WHERE fixture_id = ?
                    """,
                    rows,
                )
            else:
                rows = [
                    (
                        str(item.status).strip().upper(),
                        *_effective_goals(item),
                        item.kickoff_utc,
                        int(item.fixture_id),
                    )
                    for item in payload.items
                ]
                conn.executemany(
                    """
                    UPDATE fixtures_results
                    SET
                        status = ?,
                        goals_home = ?,
                        goals_away = ?,
                        kickoff_utc = COALESCE(?, kickoff_utc)
                    WHERE fixture_id = ?
                    """,
                    rows,
                )
            conn.commit()
    except HTTPException:
        raise
    except sqlite3.OperationalError as exc:
        logger.exception("Database error while upserting fixture results")
        raise HTTPException(status_code=500, detail="Database error while upserting fixture results") from exc
    except sqlite3.IntegrityError as exc:
        logger.exception("Integrity error while upserting fixture results")
        raise HTTPException(status_code=500, detail="Integrity error while upserting fixture results") from exc
    except Exception as exc:
        logger.exception("Unexpected error while upserting fixture results")
        raise HTTPException(
            status_code=500,
            detail="Unexpected error while upserting fixture results",
        ) from exc

    return FixturesResultsUpsertResponse(upserted=len(rows))


@router.post("/sync-results", dependencies=[Depends(require_admin)])
def papertrade_sync_results(
    payload: Optional[SyncResultsRequest] = None,
    dry_run: bool = Query(default=False),
) -> Dict[str, Any]:
    from backend.config import DATA_SOURCE_MODE
    if not dry_run and DATA_SOURCE_MODE != "free_tier" and not api_football_service.has_api_key_configured():
        raise HTTPException(
            status_code=400,
            detail="API_FOOTBALL_KEY is required for /papertrade/sync-results.",
        )

    db_path = _get_database_path()
    requested_ids = list(payload.fixture_ids) if payload and payload.fixture_ids else []
    requested_from_payload = bool(payload and payload.fixture_ids)

    try:
        with sqlite3.connect(db_path) as conn:
            conn.row_factory = sqlite3.Row
            ensure_paper_bets_schema(conn)
            ensure_fixtures_results_integrity(conn)
            conn.commit()

            if not requested_ids:
                pending_rows = conn.execute(
                    """
                    SELECT DISTINCT pb.fixture_id
                    FROM paper_bets pb
                    LEFT JOIN fixtures_results fr ON fr.fixture_id = pb.fixture_id
                    WHERE pb.result IS NULL
                      AND (
                          fr.fixture_id IS NULL
                          OR (fr.kickoff_utc IS NOT NULL AND julianday(fr.kickoff_utc) <= julianday('now'))
                      )
                    ORDER BY julianday(fr.kickoff_utc) ASC, pb.fixture_id ASC
                    """
                ).fetchall()
                requested_ids = [int(row["fixture_id"]) for row in pending_rows]

            requested = len(requested_ids)
            if requested == 0:
                out: Dict[str, Any] = {
                    "requested": 0,
                    "targeted": 0,
                    "missing_fixture_ids": [],
                    "skipped_ft": 0,
                    "api_calls": 0,
                    "updated": 0,
                    "rate_limited": False,
                    "not_returned_fixture_ids": [],
                    "api_error": None,
                }
                if dry_run:
                    out.update(
                        {
                            "dry_run": True,
                            "targeted_fixture_ids": [],
                            "fixture_decisions": [],
                        }
                    )
                return out

            placeholders = ", ".join("?" for _ in requested_ids)
            fixture_rows = conn.execute(
                f"""
                SELECT fixture_id, status, kickoff_utc
                FROM fixtures_results
                WHERE fixture_id IN ({placeholders})
                """,
                requested_ids,
            ).fetchall()
            status_by_fixture = {int(row["fixture_id"]): str(row["status"]).strip().upper() for row in fixture_rows}
            kickoff_by_fixture = {
                int(row["fixture_id"]): (
                    str(row["kickoff_utc"]).strip() if row["kickoff_utc"] is not None else None
                )
                for row in fixture_rows
            }

            missing_fixture_ids = [fid for fid in requested_ids if fid not in status_by_fixture]
            skipped_ft = sum(1 for fid in requested_ids if is_final_status(status_by_fixture.get(fid)))
            target_ids = [fid for fid in requested_ids if fid in status_by_fixture and not is_final_status(status_by_fixture[fid])]

            if dry_run:
                fixture_decisions: List[Dict[str, Any]] = []
                for fixture_id in requested_ids:
                    status = status_by_fixture.get(fixture_id)
                    kickoff_utc = kickoff_by_fixture.get(fixture_id)
                    if fixture_id not in status_by_fixture:
                        fixture_decisions.append(
                            {
                                "fixture_id": int(fixture_id),
                                "status": None,
                                "kickoff_utc": None,
                                "targeted": False,
                                "reason": "missing_in_fixtures_results",
                            }
                        )
                        continue

                    if is_final_status(status):
                        fixture_decisions.append(
                            {
                                "fixture_id": int(fixture_id),
                                "status": status,
                                "kickoff_utc": kickoff_utc,
                                "targeted": False,
                                "reason": "status_is_final",
                            }
                        )
                        continue

                    if requested_from_payload:
                        reason = "eligible_non_final_status_explicit_payload"
                    else:
                        reason = "eligible_non_final_status_and_due_kickoff_gate"
                    fixture_decisions.append(
                        {
                            "fixture_id": int(fixture_id),
                            "status": status,
                            "kickoff_utc": kickoff_utc,
                            "targeted": True,
                            "reason": reason,
                        }
                    )

                return {
                    "requested": int(requested),
                    "targeted": int(len(target_ids)),
                    "missing_fixture_ids": missing_fixture_ids,
                    "skipped_ft": int(skipped_ft),
                    "api_calls": 0,
                    "updated": 0,
                    "rate_limited": False,
                    "not_returned_fixture_ids": [],
                    "api_error": None,
                    "dry_run": True,
                    "targeted_fixture_ids": [int(fid) for fid in target_ids],
                    "fixture_decisions": fixture_decisions,
                }

            api_calls = 0
            rate_limited = False
            updated = 0
            not_returned_fixture_ids: List[int] = []
            api_error: Optional[Dict[str, Any]] = None

            if target_ids:
                try:
                    fetch_out = unified_data_source.fetch_fixtures_by_ids(target_ids)
                except ValueError as exc:
                    fetch_out = {
                        "fixtures": [],
                        "api_calls": 0,
                        "rate_limited": False,
                        "api_error": {
                            "reason": "invalid_ids",
                            "detail": str(exc),
                        },
                    }
                api_calls = int(fetch_out["api_calls"])
                rate_limited = bool(fetch_out["rate_limited"])
                raw_api_error = fetch_out.get("api_error")
                if isinstance(raw_api_error, dict) and raw_api_error:
                    api_error = raw_api_error
                fixtures = fetch_out["fixtures"] if isinstance(fetch_out.get("fixtures"), list) else []

                fixtures_by_id: Dict[int, Dict[str, Any]] = {}
                for item in fixtures:
                    fixture_id = _extract_fixture_id(item)
                    if fixture_id is None:
                        continue
                    if fixture_id not in target_ids:
                        continue
                    fixtures_by_id[fixture_id] = item

                if api_error is None:
                    not_returned_fixture_ids = [fid for fid in target_ids if fid not in fixtures_by_id]

                fr_cols = _fixtures_results_columns(conn)
                has_updated_at_utc = "updated_at_utc" in fr_cols
                has_kickoff_utc = "kickoff_utc" in fr_cols
                now_utc = _utc_now_z()

                if api_error is not None:
                    conn.commit()
                    return {
                        "requested": int(requested),
                        "targeted": int(len(target_ids)),
                        "missing_fixture_ids": missing_fixture_ids,
                        "skipped_ft": int(skipped_ft),
                        "api_calls": int(api_calls),
                        "updated": int(updated),
                        "rate_limited": bool(rate_limited),
                        "not_returned_fixture_ids": not_returned_fixture_ids,
                        "api_error": api_error,
                    }

                for fixture_id in target_ids:
                    item = fixtures_by_id.get(fixture_id)
                    if not item:
                        continue

                    status_short = _extract_fixture_status(item)
                    if not status_short:
                        continue

                    goals_home, goals_away = _extract_fixture_goals(item)
                    kickoff_utc = _extract_fixture_kickoff_utc(item)
                    is_final_flag = 1 if is_final_status(status_short) else 0

                    if has_updated_at_utc and has_kickoff_utc:
                        cur = conn.execute(
                            """
                            UPDATE fixtures_results
                            SET
                                status = ?,
                                goals_home = CASE WHEN ? = 1 THEN COALESCE(?, goals_home) ELSE NULL END,
                                goals_away = CASE WHEN ? = 1 THEN COALESCE(?, goals_away) ELSE NULL END,
                                kickoff_utc = COALESCE(?, kickoff_utc),
                                updated_at_utc = ?
                            WHERE fixture_id = ?
                            """,
                            (
                                status_short,
                                is_final_flag,
                                goals_home,
                                is_final_flag,
                                goals_away,
                                kickoff_utc,
                                now_utc,
                                int(fixture_id),
                            ),
                        )
                    elif has_updated_at_utc:
                        cur = conn.execute(
                            """
                            UPDATE fixtures_results
                            SET
                                status = ?,
                                goals_home = CASE WHEN ? = 1 THEN COALESCE(?, goals_home) ELSE NULL END,
                                goals_away = CASE WHEN ? = 1 THEN COALESCE(?, goals_away) ELSE NULL END,
                                updated_at_utc = ?
                            WHERE fixture_id = ?
                            """,
                            (
                                status_short,
                                is_final_flag,
                                goals_home,
                                is_final_flag,
                                goals_away,
                                now_utc,
                                int(fixture_id),
                            ),
                        )
                    elif has_kickoff_utc:
                        cur = conn.execute(
                            """
                            UPDATE fixtures_results
                            SET
                                status = ?,
                                goals_home = CASE WHEN ? = 1 THEN COALESCE(?, goals_home) ELSE NULL END,
                                goals_away = CASE WHEN ? = 1 THEN COALESCE(?, goals_away) ELSE NULL END,
                                kickoff_utc = COALESCE(?, kickoff_utc)
                            WHERE fixture_id = ?
                            """,
                            (
                                status_short,
                                is_final_flag,
                                goals_home,
                                is_final_flag,
                                goals_away,
                                kickoff_utc,
                                int(fixture_id),
                            ),
                        )
                    else:
                        cur = conn.execute(
                            """
                            UPDATE fixtures_results
                            SET
                                status = ?,
                                goals_home = CASE WHEN ? = 1 THEN COALESCE(?, goals_home) ELSE NULL END,
                                goals_away = CASE WHEN ? = 1 THEN COALESCE(?, goals_away) ELSE NULL END
                            WHERE fixture_id = ?
                            """,
                            (
                                status_short,
                                is_final_flag,
                                goals_home,
                                is_final_flag,
                                goals_away,
                                int(fixture_id),
                            ),
                        )
                    updated += int(cur.rowcount or 0)

                conn.commit()
    except HTTPException:
        raise
    except sqlite3.OperationalError as exc:
        logger.exception("Database error while syncing fixture results")
        raise HTTPException(status_code=500, detail="Database error while syncing fixture results") from exc
    except Exception as exc:
        logger.exception("Unexpected error while syncing fixture results")
        raise HTTPException(status_code=500, detail="Unexpected error while syncing fixture results") from exc

    return {
        "requested": int(requested),
        "targeted": int(len(target_ids)),
        "missing_fixture_ids": missing_fixture_ids,
        "skipped_ft": int(skipped_ft),
        "api_calls": int(api_calls),
        "updated": int(updated),
        "rate_limited": bool(rate_limited),
        "not_returned_fixture_ids": not_returned_fixture_ids,
        "api_error": None,
    }


@router.post("/sync-odds", dependencies=[Depends(require_admin)])
def papertrade_sync_odds(payload: SyncOddsRequest) -> Dict[str, Any]:
    db_path_raw = _get_database_path()
    db_path = normalize_sqlite_path(db_path_raw)
    if db_path != ":memory:" and not os.path.exists(db_path):
        logger.warning(
            "Skipping /papertrade/sync-odds because DB file does not exist: path=%s raw_path=%s",
            db_path,
            db_path_raw,
        )
        raise HTTPException(
            status_code=503,
            detail="Database path does not exist for /papertrade/sync-odds. Refusing to create a new SQLite file.",
        )

    requested_bookmaker_id = int(payload.bookmaker_id)
    if requested_bookmaker_id not in ALLOWED_SYNC_BOOKMAKER_IDS:
        raise HTTPException(
            status_code=422,
            detail=(
                f"bookmaker_id must be one of {list(ALLOWED_SYNC_BOOKMAKER_IDS)} "
                f"for /papertrade/sync-odds."
            ),
        )

    from backend.config import DATA_SOURCE_MODE
    if DATA_SOURCE_MODE != "free_tier" and not api_football_service.has_api_key_configured():
        raise HTTPException(
            status_code=400,
            detail="API_FOOTBALL_KEY is required for /papertrade/sync-odds.",
        )

    captured_at_utc = payload.captured_at_utc or _utc_now_z()

    try:
        with sqlite3.connect(db_path) as conn:
            conn.row_factory = sqlite3.Row
            ensure_odds_snapshots_schema(conn)

            fixture_teams_by_id = _load_fixture_teams_by_id(conn, list(payload.fixture_ids))
            out = sync_odds_for_fixture_ids(
                conn=conn,
                fixture_ids=list(payload.fixture_ids),
                fetch_fixture_odds=lambda fixture_id: unified_data_source.get_prematch_odds(
                    fixture_id, bookmaker_id=requested_bookmaker_id,
                ),
                source=str(payload.source),
                captured_at_utc=captured_at_utc,
                is_closing=bool(payload.is_closing),
                fixture_teams_by_id=fixture_teams_by_id,
                allowed_bookmaker_ids=(requested_bookmaker_id,),
                allowed_market_ids=tuple(int(market_id) for market_id in TARGET_MARKET_IDS),
                max_fixture_id_digits=(
                    odds_snapshots_service.API_FOOTBALL_ODDS_FIXTURE_ID_MAX_DIGITS
                    if DATA_SOURCE_MODE == "api_football"
                    else None
                ),
            )
            conn.commit()
    except HTTPException:
        raise
    except sqlite3.OperationalError as exc:
        logger.exception("Database error while syncing odds snapshots")
        raise HTTPException(status_code=500, detail="Database error while syncing odds snapshots") from exc
    except Exception as exc:
        logger.exception("Unexpected error while syncing odds snapshots")
        raise HTTPException(status_code=500, detail="Unexpected error while syncing odds snapshots") from exc

    return {
        "requested": int(out["requested"]),
        "eligible": int(out.get("eligible", out["requested"])),
        "processed": int(out["processed"]),
        "inserted": int(out["inserted"]),
        "updated": int(out["updated"]),
        "skipped": int(out["skipped"]),
        "error_count": int(out.get("error_count", len(out["errors"]))),
        "incompatible_fixture_ids_count": int(out.get("incompatible_fixture_ids_count", 0)),
        "incompatible_fixture_ids": list(out.get("incompatible_fixture_ids", [])),
        "remote_error_count": int(out.get("remote_error_count", 0)),
        "remote_error_fixture_ids": list(out.get("remote_error_fixture_ids", [])),
        "local_error_count": int(out.get("local_error_count", 0)),
        "local_error_fixture_ids": list(out.get("local_error_fixture_ids", [])),
        "provider_fixture_id_constraint": out.get("provider_fixture_id_constraint"),
        "errors": out["errors"],
        "captured_at_utc": captured_at_utc,
        "source": str(payload.source),
        "is_closing": bool(payload.is_closing),
    }


@router.get("/value-report", response_model=schemas.ValueReportResponse)
def papertrade_value_report(
    fixture_id: int = Query(..., gt=0),
    bookmaker_id: int = Query(TARGET_BOOKMAKER_ID, ge=1),
    source: schemas.ValueReportSource = Query(default=schemas.ValueReportSource.API_FOOTBALL),
    prefer_is_closing: bool = Query(False),
    min_prob: float = Query(0.40, ge=0.0, le=1.0),
) -> schemas.ValueReportResponse:
    if int(bookmaker_id) != int(TARGET_BOOKMAKER_ID):
        raise HTTPException(
            status_code=422,
            detail=f"bookmaker_id must be {int(TARGET_BOOKMAKER_ID)} for /papertrade/value-report.",
        )

    db_path_raw = _get_database_path()
    db_path = normalize_sqlite_path(db_path_raw)
    if db_path != ":memory:" and not os.path.exists(db_path):
        logger.warning(
            "Skipping /papertrade/value-report because DB file does not exist: path=%s raw_path=%s",
            db_path,
            db_path_raw,
        )
        raise HTTPException(
            status_code=503,
            detail="Database path does not exist for /papertrade/value-report. Refusing to create a new SQLite file.",
        )

    try:
        with sqlite3.connect(db_path) as conn:
            report = build_value_report(
                conn=conn,
                fixture_id=int(fixture_id),
                bookmaker_id=int(bookmaker_id),
                source=str(source.value),
                prefer_is_closing=bool(prefer_is_closing),
                min_prob=float(min_prob),
            )
    except sqlite3.OperationalError as exc:
        message = str(exc).lower()
        if "no such table" in message and "odds_snapshots" in message:
            raise HTTPException(
                status_code=404,
                detail="No odds snapshots available: table odds_snapshots does not exist.",
            ) from exc
        logger.exception("Database error while building value report")
        raise HTTPException(status_code=500, detail="Database error while building value report") from exc
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Unexpected error while building value report")
        raise HTTPException(status_code=500, detail="Unexpected error while building value report") from exc

    return schemas.ValueReportResponse.model_validate(report)


@router.get("/summary")
def papertrade_summary(
    snapshot_date: Optional[str] = Query(default=None),
) -> Dict[str, Any]:
    db_path = _get_database_path()
    try:
        with sqlite3.connect(db_path) as conn:
            conn.row_factory = sqlite3.Row
            ensure_paper_bets_schema(conn)

            where = ""
            params: List[Any] = []
            if snapshot_date:
                where = "WHERE snapshot_date = ?"
                params.append(snapshot_date)

            totals = conn.execute(
                f"""
                SELECT
                    COUNT(*) AS total_bets,
                    SUM(CASE WHEN result IS NULL THEN 1 ELSE 0 END) AS pending,
                    SUM(CASE WHEN result = 1 THEN 1 ELSE 0 END) AS wins,
                    SUM(CASE WHEN result = 0 THEN 1 ELSE 0 END) AS losses,
                    SUM(CASE WHEN result IS NOT NULL THEN roi ELSE 0 END) AS roi_sum,
                    AVG(CASE WHEN result IS NOT NULL THEN roi ELSE NULL END) AS roi_avg
                FROM paper_bets
                {where}
                """,
                params,
            ).fetchone()

            breakdown_market = conn.execute(
                f"""
                SELECT
                    market_id,
                    market_name,
                    COUNT(*) AS n,
                    SUM(CASE WHEN result = 1 THEN 1 ELSE 0 END) AS wins,
                    SUM(CASE WHEN result = 0 THEN 1 ELSE 0 END) AS losses,
                    SUM(CASE WHEN result IS NOT NULL THEN roi ELSE 0 END) AS roi_sum
                FROM paper_bets
                {where}
                GROUP BY market_id, market_name
                ORDER BY n DESC, roi_sum DESC, market_id ASC
                """,
                params,
            ).fetchall()

            breakdown_book = conn.execute(
                f"""
                SELECT
                    bookmaker_exec_id,
                    bookmaker_exec_name,
                    COUNT(*) AS n,
                    SUM(CASE WHEN result IS NOT NULL THEN roi ELSE 0 END) AS roi_sum
                FROM paper_bets
                {where}
                GROUP BY bookmaker_exec_id, bookmaker_exec_name
                ORDER BY n DESC, roi_sum DESC, bookmaker_exec_id ASC
                """,
                params,
            ).fetchall()
    except sqlite3.OperationalError as exc:
        logger.exception("Database error while reading papertrade summary")
        raise HTTPException(status_code=500, detail="Database error while reading papertrade summary") from exc
    except Exception as exc:
        logger.exception("Unexpected error while reading papertrade summary")
        raise HTTPException(status_code=500, detail="Unexpected error while reading papertrade summary") from exc

    total_bets = int(totals["total_bets"] or 0)
    pending = int(totals["pending"] or 0)
    wins = int(totals["wins"] or 0)
    losses = int(totals["losses"] or 0)
    settled = wins + losses
    win_rate = (wins / settled) if settled > 0 else None

    return {
        "total_bets": total_bets,
        "pending": pending,
        "wins": wins,
        "losses": losses,
        "win_rate": win_rate,
        "roi_sum": float(totals["roi_sum"] or 0.0),
        "roi_avg": float(totals["roi_avg"]) if totals["roi_avg"] is not None else None,
        "breakdown_by_market": [
            {
                "market_id": int(r["market_id"]),
                "market_name": str(r["market_name"]),
                "n": int(r["n"] or 0),
                "wins": int(r["wins"] or 0),
                "losses": int(r["losses"] or 0),
                "roi_sum": float(r["roi_sum"] or 0.0),
            }
            for r in breakdown_market
        ],
        "breakdown_by_book": [
            {
                "bookmaker_exec_id": int(r["bookmaker_exec_id"]),
                "bookmaker_exec_name": str(r["bookmaker_exec_name"]),
                "n": int(r["n"] or 0),
                "roi_sum": float(r["roi_sum"] or 0.0),
            }
            for r in breakdown_book
        ],
    }


@router.get("/bets")
def papertrade_bets(
    snapshot_date: Optional[str] = Query(default=None),
    market_id: Optional[int] = Query(default=None),
    result: Optional[Literal["pending", "win", "loss"]] = Query(default=None),
    limit: int = Query(default=200, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
) -> Dict[str, Any]:
    db_path = _get_database_path()
    try:
        with sqlite3.connect(db_path) as conn:
            conn.row_factory = sqlite3.Row
            ensure_paper_bets_schema(conn)

            # Check if fixtures_results table exists for JOIN
            has_fr = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='fixtures_results'"
            ).fetchone() is not None

            where_clauses: List[str] = []
            params: List[Any] = []

            prefix = "pb." if has_fr else ""

            if snapshot_date:
                where_clauses.append(f"{prefix}snapshot_date = ?")
                params.append(snapshot_date)

            if market_id is not None:
                where_clauses.append(f"{prefix}market_id = ?")
                params.append(int(market_id))

            if result == "pending":
                where_clauses.append(f"{prefix}result IS NULL")
            elif result == "win":
                where_clauses.append(f"{prefix}result = 1")
            elif result == "loss":
                where_clauses.append(f"{prefix}result = 0")

            where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""

            if has_fr:
                rows = conn.execute(
                    f"""
                    SELECT
                        pb.id, pb.snapshot_date, pb.fixture_id, pb.market_id, pb.market_name,
                        pb.selection, pb.bookmaker_exec_id, pb.bookmaker_exec_name,
                        pb.odd_exec, pb.fair_odds, pb.edge, pb.ev_market, pb.kickoff_utc,
                        pb.status_at_pick, pb.picked_at_utc, pb.settled_at_utc,
                        pb.result, pb.roi, pb.note, pb.stake, pb.closing_odds,
                        pb.clv, pb.closing_captured_at_utc,
                        fr.home_team, fr.away_team, fr.league_id,
                        fr.home_team_logo, fr.away_team_logo
                    FROM paper_bets pb
                    LEFT JOIN fixtures_results fr ON pb.fixture_id = fr.fixture_id
                    {where_sql}
                    ORDER BY pb.picked_at_utc DESC, pb.id DESC
                    LIMIT ? OFFSET ?
                    """,
                    [*params, int(limit), int(offset)],
                ).fetchall()
            else:
                rows = conn.execute(
                    f"""
                    SELECT *, NULL AS home_team, NULL AS away_team, NULL AS league_id, NULL AS home_team_logo, NULL AS away_team_logo
                    FROM paper_bets
                    {where_sql}
                    ORDER BY picked_at_utc DESC, id DESC
                    LIMIT ? OFFSET ?
                    """,
                    [*params, int(limit), int(offset)],
                ).fetchall()
    except sqlite3.OperationalError as exc:
        logger.exception("Database error while reading paper bets")
        raise HTTPException(status_code=500, detail="Database error while reading paper bets") from exc
    except Exception as exc:
        logger.exception("Unexpected error while reading paper bets")
        raise HTTPException(status_code=500, detail="Unexpected error while reading paper bets") from exc

    items = [dict(r) for r in rows]
    return {
        "count": len(items),
        "items": items,
    }


@router.get("/performance")
def papertrade_performance(
    market_id: Optional[int] = Query(default=None, ge=1),
) -> Dict[str, Any]:
    """Performance metrics: ROI, win rate, CLV, beat-the-close rate.

    Returns overall metrics and per-market breakdown with CLV tracking.
    CLV (Closing Line Value) = ln(pick_odds / closing_odds).
    Positive CLV means we consistently beat the closing line — the #1
    indicator of long-term profitability in sports betting.
    """
    db_path = _get_database_path()
    by_league: List[Dict[str, Any]] = []
    try:
        with sqlite3.connect(db_path) as conn:
            conn.row_factory = sqlite3.Row
            ensure_paper_bets_schema(conn)

            overall = fetch_overall_metrics(conn)

            # Per-market CLV breakdown
            market_filter = ""
            params: List[Any] = []
            if market_id is not None:
                market_filter = "WHERE market_id = ?"
                params.append(int(market_id))

            per_market_rows = conn.execute(
                f"""
                SELECT
                    market_id,
                    market_name,
                    COUNT(*) AS total_bets,
                    SUM(CASE WHEN result IS NOT NULL THEN 1 ELSE 0 END) AS settled,
                    SUM(CASE WHEN result = 1 THEN 1 ELSE 0 END) AS wins,
                    AVG(CASE WHEN result IS NOT NULL THEN CAST(result AS REAL) END) AS winrate,
                    SUM(roi) AS roi_sum,
                    AVG(roi) AS roi_avg,
                    AVG(clv) AS avg_clv,
                    SUM(CASE WHEN clv > 0 THEN 1 ELSE 0 END) AS beat_close_count,
                    SUM(CASE WHEN clv IS NOT NULL THEN 1 ELSE 0 END) AS clv_count,
                    AVG(edge) AS avg_edge,
                    AVG(stake) AS avg_stake
                FROM paper_bets
                {market_filter}
                GROUP BY market_id, market_name
                ORDER BY settled DESC
                """,
                params,
            ).fetchall()

            per_market = []
            for row in per_market_rows:
                clv_count = float(row["clv_count"] or 0)
                per_market.append({
                    "market_id": int(row["market_id"]),
                    "market_name": str(row["market_name"]),
                    "total_bets": int(row["total_bets"]),
                    "settled": int(row["settled"] or 0),
                    "wins": int(row["wins"] or 0),
                    "winrate": float(row["winrate"]) if row["winrate"] is not None else None,
                    "roi_sum": float(row["roi_sum"] or 0),
                    "roi_avg": float(row["roi_avg"]) if row["roi_avg"] is not None else None,
                    "avg_clv": float(row["avg_clv"]) if row["avg_clv"] is not None else None,
                    "beat_close_rate": float(row["beat_close_count"] or 0) / clv_count if clv_count > 0 else None,
                    "clv_sample_size": int(clv_count),
                    "avg_edge": float(row["avg_edge"]) if row["avg_edge"] is not None else None,
                    "avg_stake": float(row["avg_stake"]) if row["avg_stake"] is not None else None,
                })

            # Per-league CLV breakdown (join with fixtures_results for league_id).
            by_league: List[Dict[str, Any]] = []
            try:
                league_rows = conn.execute(
                    """
                    SELECT
                        fr.league_id,
                        COUNT(*) AS total_bets,
                        SUM(CASE WHEN pb.result IS NOT NULL THEN 1 ELSE 0 END) AS settled,
                        SUM(CASE WHEN pb.result = 1 THEN 1 ELSE 0 END) AS wins,
                        AVG(CASE WHEN pb.result IS NOT NULL THEN CAST(pb.result AS REAL) END) AS winrate,
                        SUM(pb.roi) AS roi_sum,
                        AVG(pb.roi) AS roi_avg,
                        AVG(pb.clv) AS avg_clv,
                        SUM(CASE WHEN pb.clv > 0 THEN 1 ELSE 0 END) AS beat_close_count,
                        SUM(CASE WHEN pb.clv IS NOT NULL THEN 1 ELSE 0 END) AS clv_count
                    FROM paper_bets pb
                    JOIN fixtures_results fr ON pb.fixture_id = fr.fixture_id
                    GROUP BY fr.league_id
                    ORDER BY settled DESC
                    """,
                ).fetchall()
                for row in league_rows:
                    clv_n = float(row["clv_count"] or 0)
                    by_league.append({
                        "league_id": int(row["league_id"]),
                        "total_bets": int(row["total_bets"]),
                        "settled": int(row["settled"] or 0),
                        "wins": int(row["wins"] or 0),
                        "winrate": float(row["winrate"]) if row["winrate"] is not None else None,
                        "roi_sum": float(row["roi_sum"] or 0),
                        "roi_avg": float(row["roi_avg"]) if row["roi_avg"] is not None else None,
                        "avg_clv": float(row["avg_clv"]) if row["avg_clv"] is not None else None,
                        "beat_close_rate": float(row["beat_close_count"] or 0) / clv_n if clv_n > 0 else None,
                        "clv_sample_size": int(clv_n),
                    })
            except sqlite3.OperationalError:
                pass  # fixtures_results table may not exist yet

    except sqlite3.OperationalError as exc:
        logger.exception("Database error in performance metrics")
        raise HTTPException(status_code=500, detail="Database error in performance metrics") from exc

    return {
        "overall": overall,
        "by_market": per_market,
        "by_league": by_league,
    }


@router.get("/calibration-report")
def papertrade_calibration_report(
    market_id: Optional[int] = Query(default=None, ge=1),
    bucket_width: float = Query(default=0.1, ge=0.01, le=0.5),
) -> Dict[str, Any]:
    """Calibration monitoring: reliability diagram data, Brier, log-loss, ECE.

    Computes metrics from settled prematch_value_signals rows where
    outcome IS NOT NULL.  Groups predicted probabilities into buckets
    of *bucket_width* and compares predicted vs. observed rates.
    """
    import math

    db_path = _get_database_path()
    try:
        with sqlite3.connect(db_path) as conn:
            conn.row_factory = sqlite3.Row

            where = ["outcome IS NOT NULL", "p_ref_raw IS NOT NULL", "p_ref_raw > 0"]
            params: List[Any] = []
            if market_id is not None:
                where.append("market_id = ?")
                params.append(int(market_id))

            where_sql = " AND ".join(where)
            rows = conn.execute(
                f"""
                SELECT market_id, p_ref_raw, outcome
                FROM prematch_value_signals
                WHERE {where_sql}
                ORDER BY market_id, p_ref_raw
                """,
                params,
            ).fetchall()
    except sqlite3.OperationalError as exc:
        logger.exception("Database error in calibration report")
        raise HTTPException(
            status_code=500,
            detail="Database error in calibration report",
        ) from exc

    if not rows:
        return {
            "n_samples": 0,
            "brier_score": None,
            "log_loss": None,
            "ece": None,
            "buckets": [],
            "by_market": {},
        }

    # --- global metrics ---
    brier_sum = 0.0
    logloss_sum = 0.0
    n_total = 0
    eps = 1e-15

    # --- per-bucket accumulators ---
    bucket_data: Dict[str, Dict[str, float]] = {}
    # --- per-market accumulators ---
    market_data: Dict[int, Dict[str, float]] = {}

    for row in rows:
        mid = int(row["market_id"])
        p = float(row["p_ref_raw"])
        o = int(row["outcome"])
        p_clamped = max(eps, min(1.0 - eps, p))

        brier_sum += (p_clamped - o) ** 2
        logloss_sum += -(o * math.log(p_clamped) + (1 - o) * math.log(1 - p_clamped))
        n_total += 1

        # bucket key
        bucket_lower = math.floor(p / bucket_width) * bucket_width
        bucket_key = f"{bucket_lower:.2f}-{bucket_lower + bucket_width:.2f}"
        bd = bucket_data.setdefault(bucket_key, {"sum_pred": 0.0, "sum_obs": 0.0, "n": 0.0})
        bd["sum_pred"] += p_clamped
        bd["sum_obs"] += float(o)
        bd["n"] += 1.0

        # per-market
        md = market_data.setdefault(mid, {"brier_sum": 0.0, "ll_sum": 0.0, "n": 0.0})
        md["brier_sum"] += (p_clamped - o) ** 2
        md["ll_sum"] += -(o * math.log(p_clamped) + (1 - o) * math.log(1 - p_clamped))
        md["n"] += 1.0

    brier_score = brier_sum / n_total if n_total > 0 else None
    log_loss_val = logloss_sum / n_total if n_total > 0 else None

    # ECE and bucket details
    ece_sum = 0.0
    buckets_out: List[Dict[str, Any]] = []
    for bk in sorted(bucket_data.keys()):
        bd = bucket_data[bk]
        n_b = int(bd["n"])
        if n_b <= 0:
            continue
        mean_pred = bd["sum_pred"] / n_b
        mean_obs = bd["sum_obs"] / n_b
        bucket_error = abs(mean_pred - mean_obs)
        ece_sum += n_b * bucket_error
        buckets_out.append({
            "bucket": bk,
            "n": n_b,
            "mean_predicted": round(mean_pred, 4),
            "observed_rate": round(mean_obs, 4),
            "calibration_error": round(bucket_error, 4),
        })
    ece = ece_sum / n_total if n_total > 0 else None

    by_market: Dict[str, Dict[str, Any]] = {}
    for mid, md in sorted(market_data.items()):
        n_m = int(md["n"])
        by_market[str(mid)] = {
            "n": n_m,
            "brier_score": round(md["brier_sum"] / n_m, 6) if n_m > 0 else None,
            "log_loss": round(md["ll_sum"] / n_m, 6) if n_m > 0 else None,
        }

    return {
        "n_samples": n_total,
        "brier_score": round(brier_score, 6) if brier_score is not None else None,
        "log_loss": round(log_loss_val, 6) if log_loss_val is not None else None,
        "ece": round(ece, 6) if ece is not None else None,
        "buckets": buckets_out,
        "by_market": by_market,
    }


# ---------------------------------------------------------------------------
# Bankroll & execution confirmation endpoints
# ---------------------------------------------------------------------------


def fetch_bankroll_metrics(conn: sqlite3.Connection) -> Dict[str, Any]:
    """Build bankroll dashboard payload from the ledger."""
    from backend.papertrade_scope import (
        BANKROLL_INITIAL_EUR,
        BANKROLL_RUIN_THRESHOLD_EUR,
        BANKROLL_TARGET_EUR,
    )

    ensure_bankroll_schema(conn)
    current = get_current_bankroll_eur(conn)
    initial = BANKROLL_INITIAL_EUR
    target = BANKROLL_TARGET_EUR
    progress = ((current - initial) / (target - initial) * 100) if target != initial else 0.0

    row = conn.execute(
        "SELECT COALESCE(SUM(stake_eur), 0), COALESCE(SUM(roi_eur), 0) FROM paper_bets WHERE stake_eur IS NOT NULL AND result IS NOT NULL"
    ).fetchone()
    total_staked = float(row[0])
    total_profit = float(row[1])

    curve = conn.execute(
        "SELECT created_at_utc, balance_after_eur, event_type FROM bankroll_ledger ORDER BY id ASC"
    ).fetchall()

    peak = initial
    max_dd = 0.0
    for entry in curve:
        bal = float(entry[1])
        if bal > peak:
            peak = bal
        dd = (peak - bal) / peak if peak > 0 else 0.0
        if dd > max_dd:
            max_dd = dd

    return {
        "bankroll": {
            "current_eur": round(current, 2),
            "initial_eur": initial,
            "target_eur": target,
            "progress_pct": round(progress, 2),
            "return_pct": round(((current - initial) / initial * 100) if initial > 0 else 0, 2),
            "is_ruined": current < BANKROLL_RUIN_THRESHOLD_EUR,
            "total_staked_eur": round(total_staked, 2),
            "total_profit_eur": round(total_profit, 2),
            "max_drawdown_pct": round(max_dd * 100, 2),
        },
        "growth_curve": [
            {"ts": str(e[0]), "balance": round(float(e[1]), 2), "event": str(e[2])}
            for e in curve
        ],
    }


@router.get("/bankroll")
def papertrade_bankroll() -> Dict[str, Any]:
    db_path = _get_database_path()
    with sqlite3.connect(db_path) as conn:
        return fetch_bankroll_metrics(conn)


@router.post("/bankroll/deposit", dependencies=[Depends(require_admin)])
def papertrade_bankroll_deposit(amount_eur: float = Query(..., gt=0)) -> Dict[str, Any]:
    db_path = _get_database_path()
    with sqlite3.connect(db_path) as conn:
        ensure_bankroll_schema(conn)
        new_balance = record_bankroll_event(conn, "deposit", None, amount_eur, note="Manual deposit")
        conn.commit()
        return {"new_balance_eur": round(new_balance, 2)}


@router.get("/bets/pending-execution")
def papertrade_pending_execution() -> List[Dict[str, Any]]:
    """List picks awaiting user confirmation (not yet executed or skipped)."""
    from backend.papertrade_scope import ODDS_STALE_HOURS, TARGET_BOOKMAKER_ID

    db_path = _get_database_path()
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        ensure_paper_bets_schema(conn)
        rows = conn.execute(
            """
            SELECT pb.id, pb.fixture_id, pb.market_id, pb.selection, pb.odd_exec, pb.stake,
                   pb.stake_eur, pb.picked_at_utc, pb.picked_at_utc AS created_at_utc, pb.execution_status,
                   fr.home_team, fr.away_team, fr.kickoff_utc
            FROM paper_bets pb
            LEFT JOIN fixtures_results fr ON pb.fixture_id = fr.fixture_id
            WHERE pb.execution_status = 'pending_execution' AND pb.result IS NULL
            ORDER BY fr.kickoff_utc ASC
            """
        ).fetchall()
        result_list: List[Dict[str, Any]] = []
        for r in rows:
            d = dict(r)
            # Odds freshness check
            odds_row = conn.execute(
                """
                SELECT captured_at_utc FROM odds_snapshots
                WHERE fixture_id = ? AND market_id = ? AND bookmaker_id = ?
                ORDER BY captured_at_utc DESC LIMIT 1
                """,
                (d["fixture_id"], d["market_id"], TARGET_BOOKMAKER_ID),
            ).fetchone()
            if odds_row and odds_row[0]:
                captured = datetime.fromisoformat(str(odds_row[0]).replace("Z", "+00:00"))
                age_hours = (datetime.now(timezone.utc) - captured).total_seconds() / 3600.0
                d["odds_age_hours"] = round(age_hours, 1)
                d["odds_stale"] = age_hours > ODDS_STALE_HOURS
            else:
                d["odds_age_hours"] = None
                d["odds_stale"] = None
            result_list.append(d)
        return result_list


@router.post("/bets/{bet_id}/confirm", dependencies=[Depends(require_admin)])
def papertrade_confirm_bet(
    bet_id: int,
    executed_odds: float = Query(..., gt=1.0),
) -> Dict[str, Any]:
    """User confirms they placed the bet, recording the actual odds obtained."""
    db_path = _get_database_path()
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        ensure_paper_bets_schema(conn)
        bet = conn.execute("SELECT id, execution_status, result FROM paper_bets WHERE id = ?", (bet_id,)).fetchone()
        if not bet:
            raise HTTPException(404, f"Bet {bet_id} not found")
        if bet["result"] is not None:
            raise HTTPException(409, f"Bet {bet_id} already settled")
        if bet["execution_status"] == "executed":
            raise HTTPException(409, f"Bet {bet_id} already confirmed")
        if bet["execution_status"] == "skipped":
            raise HTTPException(409, f"Bet {bet_id} was skipped")
        conn.execute(
            "UPDATE paper_bets SET execution_status = 'executed', executed_odds = ? WHERE id = ? AND result IS NULL",
            (executed_odds, bet_id),
        )
        conn.commit()
        return {"bet_id": bet_id, "execution_status": "executed", "executed_odds": executed_odds}


@router.post("/bets/{bet_id}/skip", dependencies=[Depends(require_admin)])
def papertrade_skip_bet(bet_id: int) -> Dict[str, Any]:
    """User skips a bet they chose not to place. No bankroll impact at settlement."""
    db_path = _get_database_path()
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        ensure_paper_bets_schema(conn)
        bet = conn.execute("SELECT id, execution_status, result FROM paper_bets WHERE id = ?", (bet_id,)).fetchone()
        if not bet:
            raise HTTPException(404, f"Bet {bet_id} not found")
        if bet["result"] is not None:
            raise HTTPException(409, f"Bet {bet_id} already settled")
        if bet["execution_status"] in ("executed", "skipped"):
            raise HTTPException(409, f"Bet {bet_id} already {bet['execution_status']}")
        conn.execute(
            "UPDATE paper_bets SET execution_status = 'skipped', executed_odds = NULL WHERE id = ? AND result IS NULL",
            (bet_id,),
        )
        conn.commit()
        return {"bet_id": bet_id, "execution_status": "skipped"}
