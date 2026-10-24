# backend/routers/agents.py
"""FastAPI endpoint for the Multi-Agent Deliberative System.

GET /agents/predict/{match_id}?market_id=1&decimal_odds=2.10

Returns ConsensusResult or NoBetSignal JSON.
"""
from __future__ import annotations

import logging
import os
import sqlite3
from typing import List, Union

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from pydantic import BaseModel

from backend import database
from backend.agents.orchestrator import DebateOrchestrator
from backend.agents.schemas import (
    ConsensusResult,
    MarketType,
    NoBetSignal,
)
from backend.deps.auth import get_current_user

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/agents",
    tags=["Agents"],
    dependencies=[Depends(get_current_user)],
)


def _get_redis_client():
    """Lazy Redis connection. Returns None if Redis is unavailable."""
    url = os.getenv("REDIS_URL")
    if not url:
        return None
    try:
        import redis
        return redis.from_url(url, decode_responses=True)
    except Exception:
        logger.warning("Redis unavailable, running without cache")
        return None


def _get_database_path() -> str:
    return os.getenv("DATABASE_PATH", database.DATABASE_PATH)


@router.get(
    "/predict/{match_id}",
    response_model=Union[ConsensusResult, NoBetSignal],
    summary="Run multi-agent debate for a fixture",
)
async def predict(
    match_id: int,
    market_id: int = Query(default=1, description="Market: 1=MW, 5=O/U2.5, 8=BTTS"),
    decimal_odds: float = Query(..., gt=1.0, le=100.0, description="Execution bookmaker decimal odds"),
    skip_context: bool = Query(default=False, description="Skip ContextAgent (Round 2) for backtesting"),
):
    """Invoke the DebateOrchestrator for a single fixture + market.

    Returns a ``ConsensusResult`` with probability, Kelly fraction, and
    impact matrix, or a ``NoBetSignal`` if an abort condition was triggered.
    """
    try:
        market = MarketType(market_id)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Unsupported market_id: {market_id}")

    db_path = _get_database_path()
    redis_client = _get_redis_client()

    try:
        conn = sqlite3.connect(db_path, timeout=20)
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
    except Exception as exc:
        logger.error("Database connection failed: %s", exc)
        raise HTTPException(status_code=500, detail="Internal database error")

    try:
        orchestrator = DebateOrchestrator(redis_client=redis_client)
        result = await orchestrator.run_debate(
            conn,
            fixture_id=match_id,
            market_id=market,
            decimal_odds=decimal_odds,
            skip_context=skip_context,
            db_path=db_path,
        )
        return result
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Agent predictions log — historical lookups
# ---------------------------------------------------------------------------


class AgentLogEntry(BaseModel):
    id: int
    fixture_id: int
    market_id: int
    agent_id: str
    prediction: float
    confidence: float
    anomaly_flag: bool
    metadata_json: str | None = None
    created_at: str


class AgentLogResponse(BaseModel):
    fixture_id: int
    entries: List[AgentLogEntry]


@router.get(
    "/log/{fixture_id}",
    response_model=AgentLogResponse,
    summary="Fetch historical agent predictions for a fixture",
)
async def agent_log(
    fixture_id: int = Path(..., gt=0, description="Fixture ID"),
):
    """Return all agent_predictions_log entries for a given fixture.

    Useful for inspecting how each agent evaluated a match after the fact.
    """
    db_path = _get_database_path()
    try:
        conn = sqlite3.connect(db_path, timeout=20)
        conn.row_factory = sqlite3.Row
    except Exception as exc:
        logger.error("Database connection failed: %s", exc)
        raise HTTPException(status_code=500, detail="Internal database error")

    try:
        rows = conn.execute(
            """
            SELECT id, fixture_id, market_id, agent_id, prediction,
                   confidence, anomaly_flag, metadata_json, created_at
            FROM agent_predictions_log
            WHERE fixture_id = ?
            ORDER BY market_id, agent_id
            """,
            (fixture_id,),
        ).fetchall()
    except sqlite3.OperationalError:
        # Table doesn't exist yet (no debates have been run)
        rows = []
    finally:
        conn.close()

    entries = [
        AgentLogEntry(
            id=r["id"],
            fixture_id=r["fixture_id"],
            market_id=r["market_id"],
            agent_id=r["agent_id"],
            prediction=r["prediction"],
            confidence=r["confidence"],
            anomaly_flag=bool(r["anomaly_flag"]),
            metadata_json=r["metadata_json"],
            created_at=r["created_at"],
        )
        for r in rows
    ]

    return AgentLogResponse(fixture_id=fixture_id, entries=entries)
