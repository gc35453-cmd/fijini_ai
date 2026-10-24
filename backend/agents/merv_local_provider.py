# backend/agents/merv_local_provider.py
"""MervLocalProvider — local LLM context provider using llama-cpp-python.

Opt-in alternative to GeminiContextProvider. Activated via:
    CONTEXT_PROVIDER=local
    MERV_MODEL_PATH=/path/to/model.gguf

Requires: pip install -r requirements-merv.txt
The llama_cpp import is ultra-lazy (inside _load_model only) so that
CONTEXT_PROVIDER=gemini never fails due to missing dependency.

IMPORTANT: Use get_merv_local_provider() to obtain a singleton instance.
Do NOT construct MervLocalProvider() directly in per-request code paths —
the GGUF model must be loaded once and shared across requests.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import sqlite3
from typing import Any, Dict, List, Optional

from backend.agents.context_utils import clamp, resolve_fixture_metadata
from backend.agents.schemas import (
    AgentAnalysis,
    ContextInsight,
    EscalationDecision,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# GBNF grammar for JSON output — guarantees parseable structure
# ---------------------------------------------------------------------------

_JSON_GRAMMAR = r"""
root   ::= "{" ws members ws "}"
members ::= pair ("," ws pair)*
pair   ::= ws string ws ":" ws value
string ::= "\"" chars "\""
chars  ::= char*
char   ::= [^"\\] | "\\" escape
escape ::= ["\\nrt/]
value  ::= string | number | "true" | "false" | "null" | array
number ::= "-"? digits ("." digits)?
digits ::= [0-9]+
array  ::= "[" ws "]" | "[" ws value ("," ws value)* ws "]"
ws     ::= [ \t\n]*
"""

# ---------------------------------------------------------------------------
# Local prompt (no web search references)
# ---------------------------------------------------------------------------


def _build_local_prompt(
    analyses: List[AgentAnalysis],
    escalation: EscalationDecision,
    match_context: str,
) -> str:
    """Build a prompt tailored for local model capabilities.

    Unlike the Gemini prompt, this:
    - Does NOT reference Google Search or web tools
    - Explicitly states the model reasons over provided data only
    - Encourages abstention when evidence is insufficient
    """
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

    return f"""You are a sports analytics context evaluator for a value betting system.

Your role is to evaluate contextual factors based ONLY on the structured data provided below. You do NOT have access to the internet, web search, or any external tools. Reason exclusively over the information given.

MATCH: {match_context}

QUANTITATIVE AGENT ANALYSES:
{agents_block}

PRE-CONSENSUS PROBABILITY: {escalation.pre_consensus_probability:.4f}
INTERIM EDGE: {escalation.interim_edge:.4f}
ESCALATION REASONS: {reasons_block}

TASK: Based on the data above, assess whether contextual factors (anomalies, agent disagreement, edge magnitude) warrant a probability adjustment.

RULES:
- Positive adjustment = factors favor the predicted outcome
- Negative adjustment = factors work against the predicted outcome
- Use 0.0 if no significant factors are evident from the data
- Be conservative: adjustments > ±0.15 require very strong evidence
- If insufficient evidence, you MUST return probability_adjustment=0.0
- Always explain your reasoning in the rationale field (minimum 10 characters)

Respond with a single JSON object with these fields:
- "probability_adjustment": number between -0.5 and 0.5
- "rationale": string explaining your reasoning (min 10 chars)
- "confidence": number between 0.0 and 1.0"""


# ---------------------------------------------------------------------------
# Provider
# ---------------------------------------------------------------------------

class MervLocalProvider:
    """Local LLM context provider. Optional — requires llama-cpp-python + GGUF model.

    Usage::

        provider = MervLocalProvider()
        insight = provider.analyze(
            conn, analyses=..., escalation=...,
            fixture_id=100, match_id="fixture_100",
        )
    """

    def __init__(
        self,
        model_path: Optional[str] = None,
        n_ctx: int = 2048,
        max_tokens: int = 512,
        temperature: float = 0.1,
        seed: Optional[int] = None,
    ) -> None:
        self._model_path = model_path or os.environ.get("MERV_MODEL_PATH")
        self._n_ctx = int(os.environ.get("MERV_N_CTX", str(n_ctx)))
        self._max_tokens = max_tokens
        self._temperature = float(
            os.environ.get("MERV_TEMPERATURE", str(temperature))
        )
        # Explicit seed parsing: None if not set, int if set (0 is valid)
        if seed is not None:
            self._seed = seed
        else:
            _env_seed = os.environ.get("MERV_SEED")
            self._seed = int(_env_seed) if _env_seed is not None else None

        self._llm = None
        self._unavailable = False
        self._model_loaded = False

    # ------------------------------------------------------------------
    # Model loading (ultra-lazy)
    # ------------------------------------------------------------------

    def _load_model(self) -> bool:
        """Lazily load the GGUF model. Returns True if ready."""
        if self._model_loaded:
            return not self._unavailable

        self._model_loaded = True

        if not self._model_path:
            logger.warning(
                "MERV_MODEL_PATH not set — MervLocalProvider disabled"
            )
            self._unavailable = True
            return False

        if not os.path.isfile(self._model_path):
            logger.warning(
                "MERV_MODEL_PATH=%s does not exist — MervLocalProvider disabled",
                self._model_path,
            )
            self._unavailable = True
            return False

        try:
            from llama_cpp import Llama  # ultra-lazy: only when actually loading
        except ImportError:
            logger.warning(
                "llama-cpp-python not installed — MervLocalProvider disabled. "
                "Install with: pip install -r requirements-merv.txt"
            )
            self._unavailable = True
            return False

        try:
            kwargs: Dict[str, Any] = {
                "model_path": self._model_path,
                "n_ctx": self._n_ctx,
                "verbose": False,
            }
            if self._seed is not None:
                kwargs["seed"] = self._seed

            self._llm = Llama(**kwargs)
            logger.info(
                "MervLocalProvider: model loaded from %s (n_ctx=%d)",
                self._model_path,
                self._n_ctx,
            )
            return True
        except Exception:
            logger.exception("MervLocalProvider: failed to load model")
            self._unavailable = True
            return False

    # ------------------------------------------------------------------
    # Inference
    # ------------------------------------------------------------------

    def _call_local_model(self, prompt: str) -> Dict[str, Any]:
        """Call the local model and return parsed JSON."""
        assert self._llm is not None

        response = self._llm.create_completion(
            prompt=prompt,
            max_tokens=self._max_tokens,
            temperature=self._temperature,
            grammar=self._get_grammar(),
        )

        text = response["choices"][0]["text"].strip()
        return json.loads(text)

    def _get_grammar(self):
        """Create a GBNF grammar for JSON constraint."""
        from llama_cpp import LlamaGrammar  # lazy import

        return LlamaGrammar.from_string(_JSON_GRAMMAR)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def analyze(
        self,
        conn: sqlite3.Connection,
        *,
        analyses: List[AgentAnalysis],
        escalation: EscalationDecision,
        fixture_id: int,
        match_id: str,
    ) -> Optional[ContextInsight]:
        """Produce a ContextInsight using the local LLM.

        Returns None if the model is unavailable or the call fails.
        """
        if not self._load_model():
            return None

        # Resolve fixture metadata for the prompt.
        meta = resolve_fixture_metadata(conn, fixture_id)
        match_context = (
            f"{meta['home_team']} vs {meta['away_team']}, "
            f"{meta['league_name']}, {meta['kickoff_utc']}"
        )

        prompt = _build_local_prompt(analyses, escalation, match_context)

        try:
            result = self._call_local_model(prompt)
        except Exception:
            logger.exception(
                "MervLocalProvider: inference failed for %s", match_id
            )
            return None

        # Validate and clamp the response.
        adjustment = clamp(
            float(result.get("probability_adjustment", 0.0)),
            -0.5,
            0.5,
        )
        confidence = clamp(
            float(result.get("confidence", 0.5)),
            0.0,
            1.0,
        )
        rationale = str(result.get("rationale", ""))
        if len(rationale) < 10:
            rationale = f"Local analysis: {rationale or 'no details provided'}"

        return ContextInsight(
            match_id=match_id,
            rationale=rationale,
            probability_adjustment=round(adjustment, 6),
            tools_used=["local_llm"],
            sources=["fixture_metadata", "agent_analyses", "escalation_context"],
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
        """Async wrapper — runs inference in a thread to avoid blocking."""
        return await asyncio.to_thread(
            self.analyze,
            conn,
            analyses=analyses,
            escalation=escalation,
            fixture_id=fixture_id,
            match_id=match_id,
        )


# ---------------------------------------------------------------------------
# Process-level singleton
# ---------------------------------------------------------------------------

_SINGLETON: Optional[MervLocalProvider] = None


def get_merv_local_provider() -> MervLocalProvider:
    """Return the process-level singleton MervLocalProvider.

    The GGUF model is loaded lazily on first analyze() call and stays
    in memory for the lifetime of the process.  This avoids reloading
    the model on every HTTP request (DebateOrchestrator is created
    per-request, but the underlying provider instance is shared).
    """
    global _SINGLETON
    if _SINGLETON is None:
        _SINGLETON = MervLocalProvider()
    return _SINGLETON
