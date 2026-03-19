# backend/agents/orchestrator.py
"""DebateOrchestrator — coordinates the multi-agent deliberative flow.

Round 1a: Run quantitative agents in parallel (asyncio.gather).
Escalation: EscalationGate evaluates edge + anomaly flags.
Round 1b: Calibration pass (placeholder — passes through for now).
Round 2:  ContextAgent via Gemini (placeholder — log + continue for now).
Round 3:  ConsensusEngine produces final result.

Includes Redis cache with dynamic TTL and odds-hash invalidation.
"""
from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
from datetime import datetime, timezone
from typing import Dict, List, Optional, Sequence, Union

from backend.agents.cache import (
    cache_get,
    cache_set,
    compute_cache_key,
    compute_ttl,
)
from backend.agents.consensus import build_consensus
from backend.agents.context_agent import ContextAgent
from backend.agents.escalation import evaluate_escalation
from backend.agents.form_agent import FormAgent
from backend.agents.historical_agent import HistoricalAgent
from backend.agents.market_agent import MarketAgent
from backend.agents.tactical_agent import TacticalAgent
from backend.agents.schemas import (
    AgentAnalysis,
    AgentRole,
    AgentTrackRecord,
    ConsensusResult,
    ContextInsight,
    EscalationDecision,
    MarketType,
    NoBetSignal,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Agent registry — extend here as new agents are implemented
# ---------------------------------------------------------------------------

_ROUND_1A_AGENTS = [
    FormAgent(),
    TacticalAgent(),
    MarketAgent(),
    HistoricalAgent(),
]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

# Hard cap on the effective ContextAgent adjustment (after confidence weighting).
# Prevents the LLM from overpowering quantitative agents.
CONTEXT_ADJ_HARD_CAP = 0.05


def _apply_context_adjustment(
    analyses: List[AgentAnalysis],
    insight: ContextInsight,
) -> List[AgentAnalysis]:
    """Apply the ContextAgent's probability adjustment to each agent's prediction.

    Creates new AgentAnalysis objects with clamped predictions.
    The adjustment is weighted by the ContextAgent's confidence,
    then hard-capped to ±CONTEXT_ADJ_HARD_CAP.
    """
    raw_adj = insight.probability_adjustment * insight.confidence
    adj = max(-CONTEXT_ADJ_HARD_CAP, min(CONTEXT_ADJ_HARD_CAP, raw_adj))
    clipped = abs(raw_adj - adj) > 1e-9

    adjusted: List[AgentAnalysis] = []
    for a in analyses:
        new_pred = max(0.0, min(1.0, a.prediction + adj))
        adjusted.append(
            AgentAnalysis(
                agent_id=a.agent_id,
                match_id=a.match_id,
                market_id=a.market_id,
                prediction=round(new_pred, 6),
                confidence=a.confidence,
                anomaly_flag=a.anomaly_flag,
                anomaly_context=a.anomaly_context,
                metadata={
                    **a.metadata,
                    "context_adjustment": adj,
                    "context_adjustment_raw": raw_adj,
                    "context_adjustment_clipped": clipped,
                },
                timestamp=a.timestamp,
            )
        )
    return adjusted


# ---------------------------------------------------------------------------
# Write serialization — prevents concurrent "database is locked" on SQLite
# ---------------------------------------------------------------------------

_prediction_write_lock = asyncio.Lock()


def _open_write_connection(db_path: str) -> sqlite3.Connection:
    """Dedicated write connection with WAL mode and extended timeout.

    Mirrors the pragmas set by the SQLAlchemy engine in ``database.py``
    but for raw sqlite3 connections used by the agent subsystem.
    """
    conn = sqlite3.connect(db_path, timeout=20)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    return conn


# ---------------------------------------------------------------------------
# Agent predictions log — persists Round 1a outputs for offline evaluation
# ---------------------------------------------------------------------------

def _ensure_predictions_log_table(conn: sqlite3.Connection) -> None:
    """Create agent_predictions_log table if it doesn't exist (idempotent)."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS agent_predictions_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            fixture_id INTEGER NOT NULL,
            market_id INTEGER NOT NULL,
            agent_id TEXT NOT NULL,
            prediction REAL NOT NULL,
            confidence REAL NOT NULL,
            anomaly_flag INTEGER NOT NULL DEFAULT 0,
            metadata_json TEXT,
            created_at TEXT NOT NULL,
            UNIQUE(fixture_id, market_id, agent_id)
        )
        """
    )


# ---------------------------------------------------------------------------
# Orchestrator
# ---------------------------------------------------------------------------

class DebateOrchestrator:
    """Coordinates the multi-agent debate for a single fixture + market.

    Usage::

        orch = DebateOrchestrator()
        result = await orch.run_debate(
            conn=conn,
            fixture_id=12345,
            market_id=MarketType.MATCH_WINNER,
            decimal_odds=2.10,
            track_records={...},
        )
    """

    def __init__(
        self,
        agents: Optional[Sequence[FormAgent]] = None,
        redis_client=None,
        context_agent: Optional[ContextAgent] = None,
    ) -> None:
        self.agents = list(agents) if agents is not None else list(_ROUND_1A_AGENTS)
        self.redis = redis_client
        self.context_agent = context_agent or ContextAgent()

    # ------------------------------------------------------------------
    # Round 1a — parallel agent execution
    # ------------------------------------------------------------------

    async def _run_round_1a(
        self,
        conn: sqlite3.Connection,
        fixture_id: int,
        market_id: MarketType,
    ) -> List[AgentAnalysis]:
        """Execute all Round 1a agents concurrently and collect results."""
        tasks = [
            agent.analyze_async(conn, fixture_id=fixture_id, market_id=market_id)
            for agent in self.agents
        ]
        raw_results = await asyncio.gather(*tasks, return_exceptions=True)

        analyses: List[AgentAnalysis] = []
        for result in raw_results:
            if isinstance(result, AgentAnalysis):
                analyses.append(result)
            # Exceptions and None results are silently dropped —
            # the ConsensusEngine handles empty input gracefully.
        return analyses

    # ------------------------------------------------------------------
    # Cache helpers
    # ------------------------------------------------------------------

    def _resolve_kickoff(
        self, conn: sqlite3.Connection, fixture_id: int,
    ) -> Optional[datetime]:
        """Look up kickoff_utc for TTL calculation."""
        try:
            row = conn.execute(
                "SELECT kickoff_utc FROM fixtures_results WHERE fixture_id = ?",
                (fixture_id,),
            ).fetchone()
            if row and row[0]:
                return datetime.fromisoformat(str(row[0]).replace("Z", "+00:00"))
        except Exception:
            pass
        return None

    def _store_cache(
        self,
        conn: sqlite3.Connection,
        fixture_id: int,
        cache_key: str,
        result: Union[ConsensusResult, NoBetSignal],
    ) -> None:
        kickoff = self._resolve_kickoff(conn, fixture_id)
        ttl = compute_ttl(kickoff)
        cache_set(self.redis, cache_key, result, ttl)

    # ------------------------------------------------------------------
    # Prediction logging
    # ------------------------------------------------------------------

    @staticmethod
    def _log_predictions(
        db_path_or_conn: Union[str, sqlite3.Connection],
        fixture_id: int,
        analyses: List[AgentAnalysis],
    ) -> None:
        """Persist Round 1a agent predictions for offline evaluation.

        Uses ``executemany`` for a single batch upsert instead of per-row
        inserts, minimising the time the SQLite write lock is held.

        Parameters
        ----------
        db_path_or_conn : str or sqlite3.Connection
            When a *str* (database path) is given, a dedicated write
            connection is opened with WAL + timeout=20 and closed after
            the batch completes.  When a *Connection* is given directly
            (e.g. in-memory DBs used by tests), it is used as-is.
        fixture_id : int
            Target fixture.
        analyses : list[AgentAnalysis]
            Agent outputs from Round 1a.
        """
        own_conn = isinstance(db_path_or_conn, str)
        conn: sqlite3.Connection
        try:
            conn = (
                _open_write_connection(db_path_or_conn)
                if own_conn
                else db_path_or_conn
            )
            _ensure_predictions_log_table(conn)
            now = datetime.now(timezone.utc).isoformat()

            params = [
                (
                    fixture_id,
                    a.market_id.value,
                    a.agent_id.value,
                    a.prediction,
                    a.confidence,
                    int(a.anomaly_flag),
                    json.dumps(a.metadata) if a.metadata else None,
                    now,
                )
                for a in analyses
            ]

            conn.executemany(
                """
                INSERT INTO agent_predictions_log
                    (fixture_id, market_id, agent_id, prediction,
                     confidence, anomaly_flag, metadata_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(fixture_id, market_id, agent_id)
                DO UPDATE SET
                    prediction = excluded.prediction,
                    confidence = excluded.confidence,
                    anomaly_flag = excluded.anomaly_flag,
                    metadata_json = excluded.metadata_json,
                    created_at = excluded.created_at
                """,
                params,
            )
            conn.commit()
        except Exception:
            try:
                conn.rollback()  # type: ignore[possibly-undefined]
            except Exception:
                pass
            logger.debug("Failed to log agent predictions", exc_info=True)
        finally:
            if own_conn:
                try:
                    conn.close()  # type: ignore[possibly-undefined]
                except Exception:
                    pass

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def run_debate(
        self,
        conn: sqlite3.Connection,
        *,
        fixture_id: int,
        market_id: MarketType,
        decimal_odds: float,
        track_records: Optional[Dict[AgentRole, AgentTrackRecord]] = None,
        market_shock: bool = False,
        skip_context: bool = False,
        db_path: str = "",
    ) -> Union[ConsensusResult, NoBetSignal]:
        """Run the full deliberative pipeline for one fixture + market.

        Parameters
        ----------
        conn : sqlite3.Connection
            Database connection for feature vector building (read path).
        fixture_id : int
            Target fixture.
        market_id : MarketType
            Betting market.
        decimal_odds : float
            Execution bookmaker decimal odds.
        track_records : dict, optional
            Per-agent track records for the target league.
            If None, default records are used (new agents start at ema_ev_brier=0.22).
        market_shock : bool
            If True, force escalation to ContextAgent (triggered by 3σ odds move).
        skip_context : bool
            If True, skip Round 2 (ContextAgent / Gemini). Used for backtesting
            and Optuna hyperparameter optimization to avoid LLM API calls.
        db_path : str
            Database file path for the dedicated write connection used by
            prediction logging.  When empty, ``conn`` is used directly
            (backward-compatible for tests with in-memory databases).

        Returns
        -------
        ConsensusResult or NoBetSignal
        """
        match_id = f"fixture_{fixture_id}"

        # --- Cache check (skip on market_shock — stale by definition) ---
        cache_key = compute_cache_key(fixture_id, market_id, decimal_odds)
        if not market_shock:
            cached = cache_get(self.redis, cache_key)
            if cached is not None:
                logger.info("Cache HIT key=%s", cache_key)
                return cached

        # Default track records for all known agents if not provided.
        if track_records is None:
            league_id = 0  # placeholder
            track_records = {
                role: AgentTrackRecord(agent_id=role, league_id=league_id)
                for role in AgentRole
            }

        # --- Round 1a: parallel agent execution ---
        analyses = await self._run_round_1a(conn, fixture_id, market_id)

        if not analyses:
            no_bet: Union[ConsensusResult, NoBetSignal] = NoBetSignal(
                match_id=match_id,
                market_id=market_id,
                reason="No agent produced a valid analysis",
            )
            self._store_cache(conn, fixture_id, cache_key, no_bet)
            return no_bet

        # --- Log raw agent predictions for offline evaluation ---
        if db_path:
            # Production: dedicated write connection + async lock + thread
            # offload to avoid blocking the event loop and serialise writes.
            async with _prediction_write_lock:
                await asyncio.to_thread(
                    self._log_predictions, db_path, fixture_id, analyses,
                )
        else:
            # Fallback for tests / in-memory DBs: write directly.
            self._log_predictions(conn, fixture_id, analyses)

        # --- Escalation gate ---
        escalation = evaluate_escalation(
            analyses, decimal_odds, market_shock=market_shock,
        )

        # --- Round 1b: calibration (pass-through for MVP) ---
        # Future: CalibrationAgent adjusts predictions here.
        calibrated = analyses

        # --- Round 2: ContextAgent (Gemini) ---
        context_insight: Optional[ContextInsight] = None
        if skip_context and escalation.should_escalate:
            logger.info(
                "skip_context=True — skipping ContextAgent for %s", match_id,
            )
        if escalation.should_escalate and not skip_context:
            logger.info(
                "Escalation triggered for %s — invoking ContextAgent", match_id,
            )
            context_insight = await self.context_agent.analyze_async(
                conn,
                analyses=analyses,
                escalation=escalation,
                fixture_id=fixture_id,
                match_id=match_id,
            )
            if context_insight is not None:
                logger.info(
                    "ContextAgent adjustment=%.4f confidence=%.2f for %s",
                    context_insight.probability_adjustment,
                    context_insight.confidence,
                    match_id,
                )
                # Apply adjustment to each agent's prediction before consensus.
                calibrated = _apply_context_adjustment(calibrated, context_insight)

        # --- Round 3: consensus ---
        result: Union[ConsensusResult, NoBetSignal] = build_consensus(
            analyses=calibrated,
            track_records=track_records,
            match_id=match_id,
            market_id=market_id,
            decimal_odds=decimal_odds,
        )

        # Attach escalation + context info.
        if isinstance(result, ConsensusResult) and escalation.should_escalate:
            escalation_note = (
                f"ESCALATION: {[r.value for r in escalation.reasons]}"
            )
            if context_insight is not None:
                raw_adj = context_insight.probability_adjustment * context_insight.confidence
                eff_adj = max(-CONTEXT_ADJ_HARD_CAP, min(CONTEXT_ADJ_HARD_CAP, raw_adj))
                if abs(raw_adj - eff_adj) > 1e-9:
                    escalation_note += (
                        f" | ContextAgent adj={eff_adj:+.4f} (clipped from {raw_adj:+.4f})"
                    )
                else:
                    escalation_note += (
                        f" | ContextAgent adj={eff_adj:+.4f}"
                    )
            result = ConsensusResult(
                **{
                    **result.model_dump(),
                    "rationale": f"{result.rationale} | {escalation_note}",
                    "escalated": True,
                    "context_insight": context_insight,
                }
            )

        # --- Cache store ---
        self._store_cache(conn, fixture_id, cache_key, result)

        return result

    def run_debate_sync(
        self,
        conn: sqlite3.Connection,
        *,
        fixture_id: int,
        market_id: MarketType,
        decimal_odds: float,
        track_records: Optional[Dict[AgentRole, AgentTrackRecord]] = None,
        market_shock: bool = False,
        skip_context: bool = False,
        db_path: str = "",
    ) -> Union[ConsensusResult, NoBetSignal]:
        """Synchronous convenience wrapper around run_debate()."""
        return asyncio.run(
            self.run_debate(
                conn,
                fixture_id=fixture_id,
                market_id=market_id,
                decimal_odds=decimal_odds,
                track_records=track_records,
                market_shock=market_shock,
                skip_context=skip_context,
                db_path=db_path,
            )
        )
