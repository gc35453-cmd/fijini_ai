import logging
import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import pandas as pd
import soccerdata as sd

from .team_mapper import get_api_team_id, get_api_team_name

logger = logging.getLogger(__name__)

# soccerdata cache limit (in minutes)
SD_NOCACHE = True  # In production, we assume daily pulls so cache can be bypassed to get fresh data


def _current_season() -> str:
    """Derive soccerdata season string from current date.

    soccerdata uses '2425' for the 2024-2025 season. Football seasons
    typically start in August, so month >= 8 means the season started
    this calendar year.
    """
    override = os.getenv("FBREF_SEASON", "").strip()
    if override:
        return override
    now = datetime.now(timezone.utc)
    year = now.year
    if now.month >= 8:
        return f"{year % 100:02d}{(year + 1) % 100:02d}"
    return f"{(year - 1) % 100:02d}{year % 100:02d}"


class SoccerDataClient:
    def __init__(self, league: str = "GER-Bundesliga", season: Optional[str] = None):
        self.league = league
        self.season = season or _current_season()

        try:
            # soccerdata relies on requests/tls_client. FBref blocks default headers
            # We can override the configuration globally or use a random sleep
            import soccerdata._config as sd_config
            sd_config.NOCACHE = True

            self.fbref = sd.FBref(leagues=league, seasons=self.season, no_cache=SD_NOCACHE)
        except Exception as e:
            logger.error(f"Failed to initialize soccerdata FBref client: {e}")
            raise

    def get_fixtures(self, target_date: Optional[str] = None) -> List[Dict[str, Any]]:
        """
        Retrieves the schedule. If target_date (YYYY-MM-DD) is provided,
        filters fixtures only for that specific day.
        Returns data mapped to API-Football format structure.
        """
        try:
            schedule = self.fbref.read_schedule()
        except Exception as e:
            logger.error(f"Failed to read schedule from FBref: {e}")
            return []

        schedule = schedule.reset_index()
        fixtures = []

        for idx, row in schedule.iterrows():
            date_str = str(row.get('date', ''))[:10]
            if target_date and date_str != target_date:
                continue

            home_team_fbref = row.get('home_team')
            away_team_fbref = row.get('away_team')

            home_id = get_api_team_id(home_team_fbref)
            away_id = get_api_team_id(away_team_fbref)

            if not home_id or not away_id:
                logger.warning(f"Could not map teams: {home_team_fbref} vs {away_team_fbref}. Skipping.")
                continue

            home_score = row.get('home_score')
            away_score = row.get('away_score')

            is_finished = pd.notna(home_score) and pd.notna(away_score)
            status_short = "FT" if is_finished else "NS"

            # Match API-Football dict structure
            fixtures.append({
                "fixture": {
                    "id": self._generate_fixture_id(date_str, home_id, away_id),
                    "date": f"{date_str}T15:30:00+00:00",  # Fake time if not available
                    "status": {
                        "short": status_short
                    }
                },
                "teams": {
                    "home": {"id": home_id, "name": get_api_team_name(home_id)},
                    "away": {"id": away_id, "name": get_api_team_name(away_id)}
                },
                "goals": {
                    "home": int(home_score) if is_finished else None,
                    "away": int(away_score) if is_finished else None
                }
            })

        return fixtures

    def _generate_fixture_id(self, date_str: str, home_id: int, away_id: int) -> int:
        """
        Calculates a deterministic fixture ID including date to avoid
        collisions between home/away legs of the same teams.
        Range 900_000_000+ avoids collision with real API-Football IDs.
        """
        date_compact = date_str.replace("-", "")[-6:]  # YYMMDD
        return int(f"9{date_compact}{home_id % 1000:03d}{away_id % 1000:03d}")

    def get_match_statistics(self, home_api_id: int, away_api_id: int) -> Optional[List[Dict[str, Any]]]:
        """
        Fetches match stats (xG, Possession, Shots) from FBRef for a past match.
        Only xG is real; other stats use fallback values.
        """
        try:
            df = self.fbref.read_schedule()
        except Exception as e:
            logger.error(f"Cannot read stats: {e}")
            return None

        df = df.reset_index()
        # Find the row for this match
        match_row = None
        for idx, row in df.iterrows():
            h_id = get_api_team_id(row.get('home_team'))
            a_id = get_api_team_id(row.get('away_team'))
            if h_id == home_api_id and a_id == away_api_id:
                match_row = row
                break

        if match_row is None:
            return None

        # FBref exposes xG natively in schedule for recent seasons
        home_xg = match_row.get('home_xg', 0.0)
        away_xg = match_row.get('away_xg', 0.0)

        # Format like API-Football
        # Note: Only xG is real data from FBref. Other stats are fallback placeholders.
        stats = []
        for team_id, xg in [(home_api_id, home_xg), (away_api_id, away_xg)]:
            stats.append({
                "team": {"id": team_id},
                "statistics": [
                    {"type": "expected_goals", "value": "%.2f" % float(xg) if pd.notna(xg) else "0.00"},
                    {"type": "Ball Possession", "value": "50%"},
                    {"type": "Total Shots", "value": 10},
                    {"type": "Shots on Goal", "value": 4}
                ]
            })

        return stats
