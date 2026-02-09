import os
import sqlite3
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query

router = APIRouter(prefix="/market", tags=["Market"])

DEFAULT_DATABASE_PATH = "database/fijini.db"
ALLOWED_MARKET_IDS = (5, 8)


def _get_database_path() -> str:
    return os.getenv("DATABASE_PATH", DEFAULT_DATABASE_PATH)


def _resolve_snapshot_date(conn: sqlite3.Connection, snapshot_date: Optional[str]) -> str:
    if snapshot_date:
        return snapshot_date

    row = conn.execute("SELECT MAX(snapshot_date) AS max_snapshot FROM prematch_value_signals").fetchone()
    latest = row["max_snapshot"] if row else None
    if not latest:
        raise HTTPException(
            status_code=404,
            detail="No prematch value signals available: table prematch_value_signals is empty.",
        )
    return str(latest)


@router.get("/value-signals")
def list_value_signals(
    snapshot_date: Optional[str] = Query(None),
    market_id: Optional[int] = Query(None),
    min_edge: float = Query(0.0),
    min_ev: float = Query(0.0),
    only_complete_baseline: bool = Query(True),
    include_incomplete: bool = Query(False),
    limit: int = Query(200, ge=1, le=1000),
    offset: int = Query(0, ge=0),
) -> Dict[str, Any]:
    if market_id is not None and market_id not in ALLOWED_MARKET_IDS:
        raise HTTPException(status_code=422, detail="market_id must be one of: 5, 8")

    db_path = _get_database_path()

    try:
        with sqlite3.connect(db_path) as conn:
            conn.row_factory = sqlite3.Row
            snapshot_date_used = _resolve_snapshot_date(conn, snapshot_date)

            where_clauses: List[str] = ["snapshot_date = ?"]
            params: List[Any] = [snapshot_date_used]

            if market_id is not None:
                where_clauses.append("market_id = ?")
                params.append(market_id)

            if only_complete_baseline:
                where_clauses.append("p_ref_novig IS NOT NULL")
                where_clauses.append("edge >= ?")
                params.append(min_edge)
                where_clauses.append("ev_market >= ?")
                params.append(min_ev)
            elif include_incomplete:
                where_clauses.append("(edge >= ? OR edge IS NULL)")
                params.append(min_edge)
                where_clauses.append("(ev_market >= ? OR ev_market IS NULL)")
                params.append(min_ev)
            else:
                where_clauses.append("edge >= ?")
                params.append(min_edge)
                where_clauses.append("ev_market >= ?")
                params.append(min_ev)

            where_sql = " AND ".join(where_clauses)
            sql = f"""
                SELECT
                    fixture_id, league_id, season, kickoff_utc, home_team, away_team,
                    market_id, market_name, selection,
                    bookmaker_ref_id, bookmaker_ref_name, bookmaker_exec_id, bookmaker_exec_name,
                    odd_ref, odd_exec, p_ref_raw, p_ref_novig, fair_odds, edge, ev_market,
                    status, goals_home, goals_away, outcome, note
                FROM prematch_value_signals
                WHERE {where_sql}
                ORDER BY
                    (edge IS NULL) ASC,
                    edge DESC,
                    (ev_market IS NULL) ASC,
                    ev_market DESC,
                    fixture_id ASC
                LIMIT ? OFFSET ?
            """
            params.extend([limit, offset])

            rows = conn.execute(sql, params).fetchall()
            items = [dict(row) for row in rows]
    except sqlite3.OperationalError as exc:
        message = str(exc).lower()
        if "no such table" in message:
            raise HTTPException(
                status_code=404,
                detail="No prematch value signals available: table prematch_value_signals does not exist.",
            ) from exc
        raise HTTPException(status_code=500, detail=f"Database error while reading signals: {exc}") from exc
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Unexpected error while reading signals: {exc}") from exc

    return {
        "snapshot_date_used": snapshot_date_used,
        "count": len(items),
        "items": items,
    }
