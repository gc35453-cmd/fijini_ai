"""
Free Tier Odds Scraper (The Odds API version)
Fetches prematch odds for 1x2 and O/U markets using the official, free REST API
of The Odds API (500 requests/month free tier). This provides 100% stability
compared to direct bookmaker scraping.
"""

import httpx
import logging
import os
from typing import Dict, Any, List

logger = logging.getLogger(__name__)

# User must set ODDS_API_KEY in .env
ODDS_API_KEY = os.getenv("ODDS_API_KEY", "")

class TheOddsApiScraper:
    def __init__(self, api_key: str = "", sport: str = "soccer_germany_bundesliga"):
        self.api_key = api_key or ODDS_API_KEY
        self.base_url = "https://api.the-odds-api.com/v4"
        self.sport = sport
        # The Odds API uses "onexbet" (not "1xbet") as the key for 1xBet
        self.bookmakers = "onexbet,pinnacle,bet365"
        # "btts" is not supported on The Odds API free tier
        self.markets = "h2h,totals"

    def fetch_odds(self) -> List[Dict[str, Any]]:
        """
        Fetches the odds from The Odds API.
        It consumes 1 quota per request (max 500/month).
        """
        if not self.api_key:
            logger.error("ODDS_API_KEY is not configured.")
            return []

        params = {
            "apiKey": self.api_key,
            "regions": "eu,uk",
            "markets": self.markets,
            "bookmakers": self.bookmakers,
            "oddsFormat": "decimal"
        }

        url = f"{self.base_url}/sports/{self.sport}/odds/"

        with httpx.Client(timeout=10.0) as client:
            try:
                response = client.get(url, params=params)
                if response.status_code == 200:
                    return response.json()
                elif response.status_code == 401:
                    logger.error("The Odds API key is invalid or unauthorized.")
                elif response.status_code == 422:
                    logger.error("The Odds API received invalid parameters.")
                elif response.status_code == 429:
                    logger.error("The Odds API quota exceeded (500/month).")
                else:
                    logger.error(f"The Odds API returned HTTP {response.status_code}")
            except Exception as e:
                logger.error(f"The Odds API fetch failed: {e}")

        return []

    def extract_odds(self, raw_matches: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        normalized_odds = []
        for match in raw_matches:
            team_1 = match.get("home_team", "Unknown")
            team_2 = match.get("away_team", "Unknown")

            bookmakers = match.get("bookmakers", [])
            for bookmaker in bookmakers:
                # E.g., title = '1xBet', 'Pinnacle', etc.
                bm_name = bookmaker.get("title")
                # Map names to API-Football IDs where possible
                bm_id_map = {"1xBet": 11, "Pinnacle": 4, "Bet365": 8}
                bm_id = bm_id_map.get(bm_name, 999)

                bets = []
                for market in bookmaker.get("markets", []):
                    market_key = market.get("key")
                    outcomes = market.get("outcomes", [])

                    if market_key == "h2h":
                        h2h_values = []
                        for o in outcomes:
                            name = o.get("name")
                            val = "Draw" if name == "Draw" else ("Home" if name == team_1 else "Away")
                            h2h_values.append({"value": val, "odd": str(o.get("price"))})
                        if len(h2h_values) == 3:
                            bets.append({"id": 1, "name": "Match Winner", "values": h2h_values})

                    elif market_key == "totals":
                        over_under_values = []
                        for o in outcomes:
                            name = o.get("name") # Usually 'Over' or 'Under'
                            point = o.get("point") # E.g., 2.5
                            if point == 2.5:
                                over_under_values.append({"value": f"{name} {point}", "odd": str(o.get("price"))})
                        if len(over_under_values) == 2:
                            bets.append({"id": 5, "name": "Goals Over/Under", "values": over_under_values})

                    elif market_key == "btts":
                        btts_values = []
                        for o in outcomes:
                            name = o.get("name")  # "Yes" or "No"
                            btts_values.append({"value": name, "odd": str(o.get("price"))})
                        if len(btts_values) == 2:
                            bets.append({"id": 8, "name": "Both Teams Score", "values": btts_values})

                if bets:
                    normalized_odds.append({
                        "teams": {"home": team_1, "away": team_2},
                        "bookmakers": [{
                            "id": bm_id,
                            "name": bm_name,
                            "bets": bets
                        }]
                    })

        return normalized_odds
