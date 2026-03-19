from __future__ import annotations

from backend.config import get_pipeline_league_ids

TARGET_BOOKMAKER_ID = 11  # 1xBet — execution bookmaker
REF_BOOKMAKER_ID = 4  # Pinnacle — sharp reference bookmaker
ALLOWED_SYNC_BOOKMAKER_IDS = (TARGET_BOOKMAKER_ID, REF_BOOKMAKER_ID)
TARGET_MARKET_IDS = (1, 5, 8, 10, 45, 80, 31)
TARGET_LEAGUE_IDS = get_pipeline_league_ids()
