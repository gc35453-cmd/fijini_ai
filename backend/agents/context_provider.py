# backend/agents/context_provider.py
"""ContextProvider Protocol — interface contract for context providers.

Both GeminiContextProvider and MervLocalProvider implement this protocol,
ensuring consistent signatures and behaviour across providers.
"""
from __future__ import annotations

import sqlite3
from typing import List, Optional, Protocol

from backend.agents.schemas import (
    AgentAnalysis,
    ContextInsight,
    EscalationDecision,
)


class ContextProvider(Protocol):
    """Protocol that all context providers must satisfy."""

    def analyze(
        self,
        conn: sqlite3.Connection,
        *,
        analyses: List[AgentAnalysis],
        escalation: EscalationDecision,
        fixture_id: int,
        match_id: str,
    ) -> Optional[ContextInsight]: ...

    async def analyze_async(
        self,
        conn: sqlite3.Connection,
        *,
        analyses: List[AgentAnalysis],
        escalation: EscalationDecision,
        fixture_id: int,
        match_id: str,
    ) -> Optional[ContextInsight]: ...
