from __future__ import annotations

import os

from backend.config import get_pipeline_league_ids

TARGET_BOOKMAKER_ID = 11  # 1xBet — execution bookmaker
REF_BOOKMAKER_ID = 4  # Pinnacle — sharp reference bookmaker
BETFAIR_BOOKMAKER_ID = 100  # Betfair Exchange


def _parse_exec_bookmaker_ids() -> tuple[int, ...]:
    raw = os.getenv("EXEC_BOOKMAKER_IDS", "").strip()
    if not raw:
        return (TARGET_BOOKMAKER_ID,)
    parsed: list[int] = []
    for token in raw.split(","):
        token = token.strip()
        if not token:
            continue
        try:
            parsed.append(int(token))
        except ValueError:
            continue
    return tuple(parsed) if parsed else (TARGET_BOOKMAKER_ID,)


EXEC_BOOKMAKER_IDS = _parse_exec_bookmaker_ids()
ALLOWED_SYNC_BOOKMAKER_IDS = (TARGET_BOOKMAKER_ID, REF_BOOKMAKER_ID)
TARGET_MARKET_IDS = (1, 5, 8, 10, 45, 80, 31)
TARGET_LEAGUE_IDS = get_pipeline_league_ids()

# --- EUR Bankroll ---
BANKROLL_CURRENCY = "EUR"
BANKROLL_INITIAL_EUR = 18.0
BANKROLL_MIN_BET_EUR = 0.10  # exchange minimum
BANKROLL_RUIN_THRESHOLD_EUR = 0.50  # stop picks if balance < this
BANKROLL_TARGET_EUR = 629.0  # ~1M ARS at current rate

# --- Adaptive Kelly ---
# More aggressive when small (faster growth), conservative when large (protect gains)
KELLY_TIERS = [
    (50.0, 0.25, 0.06),  # bankroll < 50 EUR  → 1/4 Kelly, 6% max
    (200.0, 0.167, 0.04),  # bankroll < 200 EUR → 1/6 Kelly, 4% max
    (float("inf"), 0.125, 0.03),  # bankroll >= 200 EUR → 1/8 Kelly, 3% max
]

# --- Drawdown Circuit Breaker ---
DRAWDOWN_PAUSE_THRESHOLD = 0.30  # pause if bankroll drops 30% from peak
DRAWDOWN_PAUSE_HOURS = 24  # pause duration before auto-resume

# --- Venue Activation Threshold ---
VENUE_MIN_BANKROLL_EUR = 5.0  # platform needs >= 5 EUR to receive picks

# --- Edge Confidence Monitor ---
EDGE_MONITOR_MIN_BETS = 50  # minimum settled bets before monitoring kicks in
EDGE_MONITOR_CLV_FLOOR = -0.02  # if rolling avg CLV < -2% → raise min_edge
EDGE_MONITOR_ELEVATED_MIN_EDGE = 0.05  # 5% min edge when CLV is negative

# --- Small Bankroll Focus ---
SMALL_BANKROLL_THRESHOLD_EUR = 50.0
SMALL_BANKROLL_MARKET_IDS = (1, 5)  # only M1 (1X2) + M5 (O/U) — highest CLV
SMALL_BANKROLL_PRIORITY_LEAGUES = (
    88,
    140,
    94,
    203,
)  # Eredivisie, La Liga, Primeira Liga, Süper Lig

# --- Auto-confirm Picks ---
AUTO_CONFIRM_PICKS = os.getenv("AUTO_CONFIRM_PICKS", "true").strip().lower() in ("true", "1", "yes")

# --- Odds Freshness ---
ODDS_STALE_HOURS = 2.0  # warn if pick odds are >2h old
