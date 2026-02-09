from __future__ import annotations

import os
import sqlite3
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from backend import database
from backend.deps.auth import get_current_user
from scripts.papertrade_bundesliga_value_signals import (
    ensure_paper_bets_schema,
    get_latest_snapshot_date,
    pick_paper_bets,
    settle_pending_bets,
)

router = APIRouter(
    prefix="/papertrade",
    tags=["Papertrade"],
    dependencies=[Depends(get_current_user)],
)


def _get_database_path() -> str:
    return os.getenv("DATABASE_PATH", database.DATABASE_PATH)


class PickRequest(BaseModel):
    snapshot_date: Optional[str] = None
    market_id: Optional[int] = None
    min_edge: float = 0.0
    min_ev: float = 0.0
    only_complete_baseline: bool = True
    include_incomplete: bool = False
    limit: int = Field(default=10, ge=1, le=1000)


@router.post("/pick")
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
            )
    except sqlite3.OperationalError as exc:
        raise HTTPException(status_code=500, detail=f"Database error while picking paper bets: {exc}") from exc
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Unexpected error while picking paper bets: {exc}") from exc

    return {
        "snapshot_date_used": snapshot_date_used,
        "candidates_seen": out["candidates_seen"],
        "skipped_incomplete": out["skipped_incomplete"],
        "picked_rows_inserted": out["picked_rows_inserted"],
    }


@router.post("/settle")
def papertrade_settle() -> Dict[str, int]:
    db_path = _get_database_path()
    try:
        with sqlite3.connect(db_path) as conn:
            ensure_paper_bets_schema(conn)
            settled_count = settle_pending_bets(conn)
    except sqlite3.OperationalError as exc:
        raise HTTPException(status_code=500, detail=f"Database error while settling paper bets: {exc}") from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Unexpected error while settling paper bets: {exc}") from exc

    return {"settled_count": int(settled_count)}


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
        raise HTTPException(status_code=500, detail=f"Database error while reading papertrade summary: {exc}") from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Unexpected error while reading papertrade summary: {exc}") from exc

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

            where_clauses: List[str] = []
            params: List[Any] = []

            if snapshot_date:
                where_clauses.append("snapshot_date = ?")
                params.append(snapshot_date)

            if market_id is not None:
                where_clauses.append("market_id = ?")
                params.append(int(market_id))

            if result == "pending":
                where_clauses.append("result IS NULL")
            elif result == "win":
                where_clauses.append("result = 1")
            elif result == "loss":
                where_clauses.append("result = 0")

            where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""
            rows = conn.execute(
                f"""
                SELECT
                    id,
                    snapshot_date,
                    fixture_id,
                    market_id,
                    market_name,
                    selection,
                    bookmaker_exec_id,
                    bookmaker_exec_name,
                    odd_exec,
                    fair_odds,
                    edge,
                    ev_market,
                    kickoff_utc,
                    status_at_pick,
                    picked_at_utc,
                    settled_at_utc,
                    result,
                    roi,
                    note
                FROM paper_bets
                {where_sql}
                ORDER BY picked_at_utc DESC, id DESC
                LIMIT ? OFFSET ?
                """,
                [*params, int(limit), int(offset)],
            ).fetchall()
    except sqlite3.OperationalError as exc:
        raise HTTPException(status_code=500, detail=f"Database error while reading paper bets: {exc}") from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Unexpected error while reading paper bets: {exc}") from exc

    items = [dict(r) for r in rows]
    return {
        "count": len(items),
        "items": items,
    }
