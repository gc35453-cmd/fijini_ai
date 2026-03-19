# backend/services/market_stream_service.py
"""MarketStreamService — real-time odds monitoring with 3σ anomaly detection.

Processes odds updates (from API-Football polling or future WebSocket streams),
maintains a rolling window of recent odds per fixture + market, and detects
statistically significant movements (Δ Odds > 3σ).

When a shock is detected:
  1. Invalidates the Redis cache for the affected fixture.
  2. Returns a MarketShockEvent that the caller can use to trigger a forced
     re-evaluation with market_shock=True.
"""
from __future__ import annotations

import logging
import math
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

from backend.agents.cache import invalidate_fixture_cache

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

# Number of standard deviations to consider a "shock".
SIGMA_THRESHOLD: float = 3.0

# Minimum observations before statistical detection is meaningful.
MIN_OBSERVATIONS: int = 5

# Maximum rolling window size.
MAX_WINDOW_SIZE: int = 50


# ---------------------------------------------------------------------------
# Data types
# ---------------------------------------------------------------------------

@dataclass
class OddsUpdate:
    """A single odds update from the stream."""
    fixture_id: int
    market_id: int
    selection_key: str
    odds: float
    bookmaker_id: int
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass
class MarketShockEvent:
    """Emitted when an odds movement exceeds the 3σ threshold."""
    fixture_id: int
    market_id: int
    selection_key: str
    previous_odds: float
    new_odds: float
    delta: float
    mean: float
    std: float
    z_score: float
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


# ---------------------------------------------------------------------------
# Rolling statistics tracker
# ---------------------------------------------------------------------------

class _OddsWindow:
    """Maintains a rolling window of odds deltas for one (fixture, market, selection)."""

    __slots__ = ("_deltas", "_last_odds", "_max_size")

    def __init__(self, max_size: int = MAX_WINDOW_SIZE) -> None:
        self._deltas: List[float] = []
        self._last_odds: Optional[float] = None
        self._max_size = max_size

    @property
    def last_odds(self) -> Optional[float]:
        return self._last_odds

    @property
    def n_observations(self) -> int:
        return len(self._deltas)

    def compute_delta(self, odds: float) -> Optional[float]:
        """Compute delta without recording it. Returns None on first observation."""
        if self._last_odds is None:
            return None
        return odds - self._last_odds

    def push(self, odds: float) -> Optional[float]:
        """Record a new odds value. Returns the delta if there was a previous value."""
        if self._last_odds is None:
            self._last_odds = odds
            return None

        delta = odds - self._last_odds
        self._last_odds = odds

        self._deltas.append(delta)
        if len(self._deltas) > self._max_size:
            self._deltas.pop(0)

        return delta

    def mean(self) -> float:
        """Mean of recorded deltas."""
        if not self._deltas:
            return 0.0
        return sum(self._deltas) / len(self._deltas)

    def std(self) -> float:
        """Population standard deviation of recorded deltas."""
        n = len(self._deltas)
        if n < 2:
            return 0.0
        mu = self.mean()
        variance = sum((d - mu) ** 2 for d in self._deltas) / n
        return math.sqrt(variance)


# ---------------------------------------------------------------------------
# MarketStreamService
# ---------------------------------------------------------------------------

class MarketStreamService:
    """Monitors odds movements and detects 3σ anomalies.

    Usage::

        service = MarketStreamService(redis_client=redis)
        shock = service.process_update(OddsUpdate(...))
        if shock:
            # Trigger forced re-evaluation
            orchestrator.run_debate(..., market_shock=True)
    """

    def __init__(self, redis_client=None) -> None:
        self._redis = redis_client
        # Key: (fixture_id, market_id, selection_key)
        self._windows: Dict[Tuple[int, int, str], _OddsWindow] = defaultdict(
            _OddsWindow
        )

    def process_update(self, update: OddsUpdate) -> Optional[MarketShockEvent]:
        """Process an incoming odds update and check for 3σ anomaly.

        Z-score is computed against the *pre-push* window statistics to avoid
        the outlier diluting its own detection.

        Returns a MarketShockEvent if the movement is anomalous, else None.
        """
        key = (update.fixture_id, update.market_id, update.selection_key)
        window = self._windows[key]
        previous_odds = window.last_odds

        # Compute delta before pushing (peek at what the delta would be).
        delta = window.compute_delta(update.odds)

        if delta is None:
            # First observation — just record it.
            window.push(update.odds)
            return None

        # Check if we have enough pre-existing data for detection.
        if window.n_observations < MIN_OBSERVATIONS:
            window.push(update.odds)
            return None

        # Compute z-score against PRE-push statistics.
        std = window.std()
        mean = window.mean()

        if std == 0.0:
            # All prior deltas are identical. Check if new delta diverges.
            if abs(delta - mean) > 1e-9:
                z_score = float("inf")
            else:
                window.push(update.odds)
                return None
        else:
            z_score = abs(delta - mean) / std

        # Now push the delta into the window (updates stats for future checks).
        window.push(update.odds)

        if z_score < SIGMA_THRESHOLD:
            return None

        # --- Shock detected ---
        shock = MarketShockEvent(
            fixture_id=update.fixture_id,
            market_id=update.market_id,
            selection_key=update.selection_key,
            previous_odds=previous_odds if previous_odds is not None else 0.0,
            new_odds=update.odds,
            delta=delta,
            mean=window.mean(),
            std=std,
            z_score=z_score,
            timestamp=update.timestamp,
        )

        logger.warning(
            "MARKET SHOCK: fixture=%d market=%d sel=%s "
            "delta=%.4f z=%.2f (mean=%.4f std=%.4f)",
            shock.fixture_id,
            shock.market_id,
            shock.selection_key,
            shock.delta,
            shock.z_score,
            shock.mean,
            shock.std,
        )

        # Invalidate cache for the affected fixture.
        invalidate_fixture_cache(self._redis, update.fixture_id)

        return shock

    def get_window_stats(
        self, fixture_id: int, market_id: int, selection_key: str,
    ) -> Optional[Dict]:
        """Return current window statistics for debugging/monitoring."""
        key = (fixture_id, market_id, selection_key)
        window = self._windows.get(key)
        if window is None:
            return None
        return {
            "n_observations": window.n_observations,
            "last_odds": window.last_odds,
            "mean_delta": window.mean(),
            "std_delta": window.std(),
        }

    def reset(self) -> None:
        """Clear all tracked windows."""
        self._windows.clear()
