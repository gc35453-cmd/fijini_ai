"""
Football-Data.org API client for free tier fixture/results data.

Replaces the FBref/soccerdata scraper with a stable REST API.
Free tier: 10 requests/minute, 12 competitions, current season (delayed scores).
Requires FOOTBALL_DATA_ORG_KEY env var.
"""

import logging
import os
import time
import httpx
from typing import Any, Dict, List, Optional

from .team_mapper import get_api_team_id, get_api_team_name

logger = logging.getLogger(__name__)

FOOTBALL_DATA_ORG_KEY = os.getenv("FOOTBALL_DATA_ORG_KEY", "")

# football-data.org status -> API-Football short status
_STATUS_MAP = {
    "FINISHED": "FT",
    "SCHEDULED": "NS",
    "TIMED": "NS",
    "IN_PLAY": "LIVE",
    "PAUSED": "HT",
    "POSTPONED": "PST",
    "CANCELLED": "CANC",
    "SUSPENDED": "SUSP",
    "AWARDED": "AWD",
}

# Rate limiting: max 10 req/min on free tier
_last_request_time: float = 0.0
_MIN_REQUEST_INTERVAL = 6.5  # seconds between requests (safe margin for 10/min)


def _current_season_year() -> int:
    """Football seasons start in August. Return the start year of the current season."""
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc)
    return now.year if now.month >= 8 else now.year - 1


class FootballDataOrgClient:
    def __init__(self, competition: str = "BL1", api_key: str = ""):
        self.api_key = api_key or FOOTBALL_DATA_ORG_KEY
        self.base_url = "https://api.football-data.org/v4"
        self.competition = competition

        if not self.api_key:
            logger.warning("FOOTBALL_DATA_ORG_KEY is not configured.")

    def _request(self, path: str, params: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
        """Make a rate-limited request to football-data.org."""
        global _last_request_time

        if not self.api_key:
            logger.error("FOOTBALL_DATA_ORG_KEY not set, cannot call football-data.org")
            return None

        # Rate limiting
        elapsed = time.monotonic() - _last_request_time
        if elapsed < _MIN_REQUEST_INTERVAL:
            time.sleep(_MIN_REQUEST_INTERVAL - elapsed)

        url = f"{self.base_url}/{path}"
        headers = {"X-Auth-Token": self.api_key}

        try:
            with httpx.Client(timeout=15.0) as client:
                response = client.get(url, headers=headers, params=params or {})
            _last_request_time = time.monotonic()

            if response.status_code == 200:
                return response.json()
            elif response.status_code == 429:
                logger.warning("football-data.org rate limit hit (429). Backing off.")
                return None
            else:
                logger.error("football-data.org returned HTTP %s for %s", response.status_code, path)
                return None
        except Exception as e:
            logger.error("football-data.org request failed: %s", e)
            return None

    def get_fixtures(self, target_date: Optional[str] = None, season: Optional[int] = None) -> List[Dict[str, Any]]:
        """
        Fetch matches from football-data.org.
        Returns data in API-Football dict format for compatibility.
        """
        resolved_season = season or _current_season_year()
        params: Dict[str, Any] = {"season": resolved_season}

        if target_date:
            # Filter by specific date
            params["dateFrom"] = target_date
            params["dateTo"] = target_date

        data = self._request(f"competitions/{self.competition}/matches", params)
        if not data:
            return []

        matches = data.get("matches", [])
        fixtures = []

        for match in matches:
            home_team_name = match.get("homeTeam", {}).get("name", "")
            away_team_name = match.get("awayTeam", {}).get("name", "")

            home_id = get_api_team_id(home_team_name)
            away_id = get_api_team_id(away_team_name)

            if not home_id or not away_id:
                logger.debug("Could not map teams: %s vs %s. Skipping.", home_team_name, away_team_name)
                continue

            status_raw = match.get("status", "SCHEDULED")
            status_short = _STATUS_MAP.get(status_raw, "NS")

            score = match.get("score", {})
            full_time = score.get("fullTime", {})
            home_goals = full_time.get("home")
            away_goals = full_time.get("away")

            utc_date = match.get("utcDate", "")

            fixtures.append({
                "fixture": {
                    "id": self._generate_fixture_id(utc_date[:10], home_id, away_id),
                    "date": utc_date,
                    "status": {"short": status_short},
                },
                "teams": {
                    "home": {"id": home_id, "name": get_api_team_name(home_id)},
                    "away": {"id": away_id, "name": get_api_team_name(away_id)},
                },
                "goals": {
                    "home": home_goals,
                    "away": away_goals,
                },
            })

        return fixtures

    def _generate_fixture_id(self, date_str: str, home_id: int, away_id: int) -> int:
        """Deterministic fixture ID. Range 900_000_000+ avoids collision with API-Football IDs."""
        date_compact = date_str.replace("-", "")[-6:]  # YYMMDD
        return int(f"9{date_compact}{home_id % 1000:03d}{away_id % 1000:03d}")

    def get_match_statistics(self, home_api_id: int, away_api_id: int) -> Optional[List[Dict[str, Any]]]:
        """
        football-data.org free tier does not provide advanced stats (xG, shots, etc).
        Returns placeholder stats in API-Football format for compatibility.
        """
        stats = []
        for team_id in [home_api_id, away_api_id]:
            stats.append({
                "team": {"id": team_id},
                "statistics": [
                    {"type": "expected_goals", "value": "0.00"},
                    {"type": "Ball Possession", "value": "50%"},
                    {"type": "Total Shots", "value": 0},
                    {"type": "Shots on Goal", "value": 0},
                ],
            })
        return stats
