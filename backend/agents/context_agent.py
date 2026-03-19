# backend/agents/context_agent.py
"""ContextAgent — centralized qualitative reasoning via Gemini 2.5 Flash.

Invoked by the Orchestrator in Round 2 when the EscalationGate triggers.
Receives Round 1a AgentAnalysis outputs + EscalationDecision, builds a
structured prompt, and calls Gemini in two steps:
  1. Google Search Grounding — investigate injuries, weather, etc.
  2. Structured JSON output  — parse research into a ContextInsight.

These two steps are necessary because the Gemini API does not allow
``response_mime_type="application/json"`` together with search tools.

Returns a ContextInsight with a probability adjustment [-0.5, +0.5]
and a rationale explaining the reasoning.
"""
from __future__ import annotations

import json
import logging
import os
import sqlite3
from typing import Any, Dict, List, Optional

from backend.agents.schemas import (
    AgentAnalysis,
    ContextInsight,
    EscalationDecision,
)
from backend.league_registry import LEAGUES

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

GEMINI_MODEL = "gemini-2.5-flash"

# JSON schema that Gemini must conform to via response_schema.
_RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "probability_adjustment": {
            "type": "number",
            "description": "Adjustment to apply to pre-consensus probability, between -0.5 and 0.5",
        },
        "rationale": {
            "type": "string",
            "description": "Detailed reasoning for the adjustment (min 10 chars)",
        },
        "tools_used": {
            "type": "array",
            "items": {"type": "string"},
            "description": "List of tools/sources consulted",
        },
        "sources": {
            "type": "array",
            "items": {"type": "string"},
            "description": "URLs or references used",
        },
        "confidence": {
            "type": "number",
            "description": "Confidence in the adjustment, between 0.0 and 1.0",
        },
    },
    "required": ["probability_adjustment", "rationale", "confidence"],
}


def _resolve_fixture_metadata(
    conn: sqlite3.Connection,
    fixture_id: int,
) -> Dict[str, Any]:
    """Query fixtures_results for human-readable match metadata.

    Returns a dict with keys: home_team, away_team, league_name, kickoff_utc.
    Falls back to generic values if the fixture is not found.
    """
    prev_factory = conn.row_factory
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute(
            "SELECT home_team, away_team, league_id, kickoff_utc "
            "FROM fixtures_results WHERE fixture_id = ?",
            (fixture_id,),
        ).fetchone()
    finally:
        conn.row_factory = prev_factory

    if row is None:
        return {
            "home_team": "Unknown",
            "away_team": "Unknown",
            "league_name": "Unknown League",
            "kickoff_utc": "Unknown",
        }

    league_id = int(row["league_id"]) if row["league_id"] else 0
    league_cfg = LEAGUES.get(league_id, {})
    league_name = league_cfg.get("name", f"League {league_id}")

    return {
        "home_team": row["home_team"],
        "away_team": row["away_team"],
        "league_name": league_name,
        "kickoff_utc": row["kickoff_utc"],
    }


def _build_system_prompt(
    analyses: List[AgentAnalysis],
    escalation: EscalationDecision,
    match_context: str,
) -> str:
    """Build the system prompt with agent context for Gemini."""
    agent_summaries = []
    for a in analyses:
        summary = (
            f"- {a.agent_id.value}: prediction={a.prediction:.4f}, "
            f"confidence={a.confidence:.4f}"
        )
        if a.anomaly_flag:
            summary += f", ANOMALY: {a.anomaly_context or 'flagged'}"
        agent_summaries.append(summary)

    agents_block = "\n".join(agent_summaries)
    reasons_block = ", ".join(r.value for r in escalation.reasons)

    return f"""You are a sports analytics ContextAgent for a value betting system.

Your role is to investigate contextual factors that quantitative models miss:
injuries, suspensions, weather, manager changes, team morale, tactical shifts,
and other qualitative information.

MATCH: {match_context}

CURRENT MATCH ANALYSIS (from quantitative agents):
{agents_block}

PRE-CONSENSUS PROBABILITY: {escalation.pre_consensus_probability:.4f}
INTERIM EDGE: {escalation.interim_edge:.4f}
ESCALATION REASONS: {reasons_block}

TASK: Investigate the match context using available tools (Google Search).
Then provide a probability_adjustment between -0.5 and +0.5 that should be
applied to each agent's prediction before consensus.

RULES:
- Positive adjustment = factors favor the predicted outcome (e.g., key opposition player injured)
- Negative adjustment = factors work against the predicted outcome (e.g., star striker suspended)
- Use 0.0 if no significant contextual factors found
- Be conservative: adjustments > ±0.15 require very strong evidence
- Always explain your reasoning in the rationale field

Respond with valid JSON matching the required schema."""


def _clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


# ---------------------------------------------------------------------------
# Gemini client wrapper
# ---------------------------------------------------------------------------

def _create_gemini_client():
    """Create a Gemini client using google-genai SDK.

    Requires GEMINI_API_KEY environment variable.
    Returns None if the key is not configured.
    """
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        logger.warning("GEMINI_API_KEY not set — ContextAgent disabled")
        return None

    from google import genai  # noqa: E402 — lazy import

    client = genai.Client(api_key=api_key)
    return client


def _call_gemini(
    client,
    system_prompt: str,
    match_context: str,
) -> dict:
    """Call Gemini in two steps: search grounding, then structured JSON.

    The Gemini API does not allow ``response_mime_type="application/json"``
    together with ``tools=[GoogleSearch]``, so we split the work:

    1. **Research call** — Google Search Grounding enabled, free-form text
       response with match context (injuries, suspensions, etc.).
    2. **Structured call** — no tools, ``response_mime_type`` +
       ``response_schema`` to parse the research into a typed JSON object.

    Returns parsed JSON dict from step 2.
    """
    from google.genai import types  # noqa: E402 — lazy import

    # Step 1: Research via Google Search Grounding (free-form text).
    google_search_tool = types.Tool(
        google_search=types.GoogleSearch(),
    )

    research_response = client.models.generate_content(
        model=GEMINI_MODEL,
        contents=(
            f"Investigate the following football match. Search for recent news "
            f"about injuries, suspensions, team motivation, weather, and any "
            f"factors that could affect the outcome.\n\n{match_context}"
        ),
        config=types.GenerateContentConfig(
            system_instruction=system_prompt,
            tools=[google_search_tool],
            temperature=0.3,
        ),
    )
    research_text = research_response.text

    # Step 2: Structured JSON output from the research.
    structured_response = client.models.generate_content(
        model=GEMINI_MODEL,
        contents=(
            f"Based on this research, provide your final assessment as JSON.\n\n"
            f"RESEARCH:\n{research_text}\n\n"
            f"ORIGINAL INSTRUCTIONS:\n{system_prompt}"
        ),
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=_RESPONSE_SCHEMA,
            temperature=0.1,
        ),
    )

    return json.loads(structured_response.text)


# ---------------------------------------------------------------------------
# ContextAgent
# ---------------------------------------------------------------------------

class ContextAgent:
    """Qualitative reasoning agent backed by Gemini 2.5 Flash.

    Usage::

        agent = ContextAgent()
        insight = await agent.analyze(
            analyses=round_1a_results,
            escalation=escalation_decision,
            match_id="fixture_12345",
        )
    """

    def __init__(self, client=None) -> None:
        """Initialize with an optional pre-configured Gemini client.

        If client is None, one will be created lazily from GEMINI_API_KEY.
        """
        self._client = client
        self._client_initialized = client is not None

    def _get_client(self):
        """Lazy client initialization."""
        if not self._client_initialized:
            self._client = _create_gemini_client()
            self._client_initialized = True
        return self._client

    def analyze(
        self,
        conn: sqlite3.Connection,
        *,
        analyses: List[AgentAnalysis],
        escalation: EscalationDecision,
        fixture_id: int,
        match_id: str,
    ) -> Optional[ContextInsight]:
        """Produce a ContextInsight by querying Gemini.

        Returns None if Gemini is unavailable or the call fails.
        """
        client = self._get_client()
        if client is None:
            logger.warning("ContextAgent: no Gemini client available, skipping")
            return None

        # Resolve real match metadata for the search prompt.
        meta = _resolve_fixture_metadata(conn, fixture_id)
        match_context = (
            f"{meta['home_team']} vs {meta['away_team']}, "
            f"{meta['league_name']}, {meta['kickoff_utc']}"
        )

        system_prompt = _build_system_prompt(analyses, escalation, match_context)

        try:
            result = _call_gemini(client, system_prompt, match_context)
        except Exception:
            logger.exception("ContextAgent: Gemini call failed for %s", match_id)
            return None

        # Validate and clamp the response.
        adjustment = _clamp(
            float(result.get("probability_adjustment", 0.0)),
            -0.5, 0.5,
        )
        confidence = _clamp(
            float(result.get("confidence", 0.5)),
            0.0, 1.0,
        )
        rationale = str(result.get("rationale", ""))
        if len(rationale) < 10:
            rationale = f"Gemini analysis: {rationale or 'no details provided'}"

        tools_used = result.get("tools_used") or []
        sources = result.get("sources") or []

        return ContextInsight(
            match_id=match_id,
            rationale=rationale,
            probability_adjustment=round(adjustment, 6),
            tools_used=tools_used,
            sources=sources,
            confidence=confidence,
        )

    async def analyze_async(
        self,
        conn: sqlite3.Connection,
        *,
        analyses: List[AgentAnalysis],
        escalation: EscalationDecision,
        fixture_id: int,
        match_id: str,
    ) -> Optional[ContextInsight]:
        """Async wrapper for use in the orchestrator."""
        return self.analyze(
            conn,
            analyses=analyses,
            escalation=escalation,
            fixture_id=fixture_id,
            match_id=match_id,
        )
