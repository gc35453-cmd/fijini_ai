"""
Unified Data Source Proxy for Fijini.ai

This module acts as a proxy for all data ingestion across the platform.
It interrogates the global config `DATA_SOURCE_MODE` and routes calls either
to the traditional paid `api_football_service` or to the `free_tier_provider`.
"""

import logging
import os
import sqlite3
import time
from typing import Any, Dict, List, Mapping, Optional

from backend.config import DATA_SOURCE_MODE
from backend.services import api_football_service as af_service
from backend.services.free_tier_provider.football_data_org_client import FootballDataOrgClient
from backend.services.free_tier_provider.xbet_scraper import TheOddsApiScraper

logger = logging.getLogger(__name__)

_fdo_clients: Dict[int, FootballDataOrgClient] = {}
_odds_scrapers: Dict[int, TheOddsApiScraper] = {}

# Cache for The Odds API responses, keyed by league_id
_odds_cache: Dict[int, List[Dict[str, Any]]] = {}
_odds_cache_time: Dict[int, float] = {}
_ODDS_CACHE_TTL = 300  # 5 minutes

_DEFAULT_LEAGUE_ID = 78


def _get_fdo_client(league_id: int = _DEFAULT_LEAGUE_ID) -> FootballDataOrgClient:
    if league_id not in _fdo_clients:
        from backend.league_registry import LEAGUES
        league_cfg = LEAGUES.get(league_id, {})
        fdo_code = league_cfg.get("fdo_code", "BL1")
        _fdo_clients[league_id] = FootballDataOrgClient(competition=fdo_code)
    return _fdo_clients[league_id]


def _get_odds_scraper(league_id: int = _DEFAULT_LEAGUE_ID) -> TheOddsApiScraper:
    if league_id not in _odds_scrapers:
        from backend.league_registry import LEAGUES
        league_cfg = LEAGUES.get(league_id, {})
        sport_key = league_cfg.get("sport_key", "soccer_germany_bundesliga")
        _odds_scrapers[league_id] = TheOddsApiScraper(sport=sport_key)
    return _odds_scrapers[league_id]


def _get_db_path() -> str:
    from backend import database
    return os.getenv("DATABASE_PATH", database.DATABASE_PATH)


def _get_cached_odds(league_id: int = _DEFAULT_LEAGUE_ID) -> List[Dict[str, Any]]:
    """Fetch odds from The Odds API with caching (1 API call returns all fixtures)."""
    now = time.monotonic()
    cached_time = _odds_cache_time.get(league_id, 0.0)
    if league_id in _odds_cache and (now - cached_time) < _ODDS_CACHE_TTL:
        return _odds_cache[league_id]

    scraper = _get_odds_scraper(league_id)
    raw = scraper.fetch_odds()
    normalized = scraper.extract_odds(raw)
    _odds_cache[league_id] = normalized
    _odds_cache_time[league_id] = now
    return normalized


_TEAM_ALIASES = {
    "munchen": "munich",
    "monchengladbach": "gladbach",
    "m'gladbach": "gladbach",
    "mgladbach": "gladbach",
    "1899 hoffenheim": "hoffenheim",
    "tsg hoffenheim": "hoffenheim",
    "1 koln": "koln",
    "rb leipzig": "leipzig",
    "rasenballsport leipzig": "leipzig",
}


def _normalize_team_name(name: str) -> str:
    """Normalize team name for fuzzy matching."""
    import unicodedata
    nfkd = unicodedata.normalize("NFKD", name)
    ascii_name = "".join(c for c in nfkd if not unicodedata.combining(c))
    result = ascii_name.strip().lower().replace("fc ", "").replace(" fc", "").replace(".", "").strip()
    for alias, canonical in _TEAM_ALIASES.items():
        if alias in result:
            result = result.replace(alias, canonical)
            break
    return result


def _resolve_fixture_teams(fixture_id: int) -> Optional[Dict[str, str]]:
    """Look up home_team and away_team from fixtures_results by fixture_id."""
    db_path = _get_db_path()
    try:
        with sqlite3.connect(db_path) as conn:
            row = conn.execute(
                "SELECT home_team, away_team FROM fixtures_results WHERE fixture_id = ?",
                (fixture_id,),
            ).fetchone()
        if row:
            return {"home": row[0], "away": row[1]}
    except Exception:
        logger.debug("Could not resolve fixture teams for fixture_id=%s", fixture_id)
    return None


def fetch_json(endpoint: str, params: Dict[str, Any]) -> Dict[str, Any]:
    """
    Proxy equivalent replacements for direct HTTP calls.
    It intercepts '/fixtures', '/fixtures/statistics', and '/odds'.
    """
    if DATA_SOURCE_MODE == "api_football":
        # Let api_football_service do the real call
        data, _, _ = af_service._request_json(endpoint, params)
        return data

    elif DATA_SOURCE_MODE == "free_tier":
        if endpoint == "fixtures":
            date_target = params.get("date") or params.get("from")
            date_iso = str(date_target)[:10] if date_target else None
            league_id = int(params.get("league", _DEFAULT_LEAGUE_ID))

            season = params.get("season")
            season_int = int(season) if season is not None else None
            logger.info("[UnifiedProxy] Routing '/fixtures' to football-data.org for date=%s league=%s season=%s", date_iso, league_id, season_int)
            client = _get_fdo_client(league_id)
            fixtures = client.get_fixtures(target_date=date_iso, season=season_int)
            return {"response": fixtures}

        elif endpoint.startswith("fixtures/statistics"):
            fixture_id = params.get("fixture", 0)
            home_id = params.get("home_api_id")
            away_id = params.get("away_api_id")

            if not home_id or not away_id:
                logger.warning("[UnifiedProxy] Missing 'home_api_id'/'away_api_id' in params for Free Tier.")
                return {"response": []}

            league_id = _resolve_fixture_league_id(int(fixture_id)) if fixture_id else _DEFAULT_LEAGUE_ID
            logger.info("[UnifiedProxy] Routing '/fixtures/statistics' to football-data.org for %s vs %s", home_id, away_id)
            client = _get_fdo_client(league_id or _DEFAULT_LEAGUE_ID)
            stats = client.get_match_statistics(home_api_id=home_id, away_api_id=away_id)
            return {"response": stats if stats else []}

        elif endpoint == "odds":
            fixture_id = params.get("fixture", 0)
            bookmaker_id = params.get("bookmaker")
            logger.info(f"[UnifiedProxy] Routing '/odds' to The Odds API for fixture {fixture_id}")
            result = get_prematch_odds(int(fixture_id), bookmaker_id=int(bookmaker_id) if bookmaker_id else None)
            return result.get("payload", {"response": []})

    raise ValueError(f"Unknown DATA_SOURCE_MODE: {DATA_SOURCE_MODE}")


def get_prematch_odds(fixture_id: int, bookmaker_id: Optional[int] = None, league_id: Optional[int] = None) -> Dict[str, Any]:
    """
    Fetch prematch odds for a fixture. Returns data in the same format as
    api_football_service.fetch_odds_by_fixture_meta():
        {"payload": {"response": [...]}, "api_calls": 1, "rate_limited": False}
    """
    if DATA_SOURCE_MODE == "api_football":
        return af_service.fetch_odds_by_fixture_meta(fixture_id, bookmaker_id=bookmaker_id)

    # free_tier mode: use The Odds API with caching
    resolved_league = league_id or _resolve_fixture_league_id(fixture_id) or _DEFAULT_LEAGUE_ID
    try:
        all_odds = _get_cached_odds(resolved_league)
    except Exception as exc:
        logger.error("Failed to fetch odds from The Odds API: %s", exc)
        return {
            "payload": {"response": []},
            "api_calls": 1,
            "rate_limited": False,
            "api_error": {"reason": "odds_api_error", "detail": str(exc)},
        }

    # Resolve fixture_id to team names from DB
    teams = _resolve_fixture_teams(fixture_id)
    if not teams:
        return {
            "payload": {"response": []},
            "api_calls": 0,
            "rate_limited": False,
            "api_error": {"reason": "fixture_not_found", "detail": f"fixture_id={fixture_id}"},
        }

    home_norm = _normalize_team_name(teams["home"])
    away_norm = _normalize_team_name(teams["away"])

    # Find matching odds entry by team names
    matched_bookmakers: List[Dict[str, Any]] = []
    for entry in all_odds:
        entry_teams = entry.get("teams", {})
        entry_home = _normalize_team_name(entry_teams.get("home", ""))
        entry_away = _normalize_team_name(entry_teams.get("away", ""))

        if home_norm in entry_home or entry_home in home_norm:
            if away_norm in entry_away or entry_away in away_norm:
                for bm in entry.get("bookmakers", []):
                    if bookmaker_id is None or bm.get("id") == bookmaker_id:
                        matched_bookmakers.append(bm)

    if not matched_bookmakers:
        return {
            "payload": {"response": []},
            "api_calls": 0,
            "rate_limited": False,
        }

    response = [{
        "fixture": {"id": fixture_id},
        "bookmakers": matched_bookmakers,
    }]

    return {
        "payload": {"response": response},
        "api_calls": 0,  # cached, no new API call
        "rate_limited": False,
    }


def _resolve_fixture_league_id(fixture_id: int) -> Optional[int]:
    """Look up league_id for a fixture from fixtures_results."""
    db_path = _get_db_path()
    try:
        with sqlite3.connect(db_path) as conn:
            row = conn.execute(
                "SELECT league_id FROM fixtures_results WHERE fixture_id = ?",
                (fixture_id,),
            ).fetchone()
        if row:
            return int(row[0])
    except Exception:
        pass
    return None


def fetch_fixtures_by_ids(fixture_ids: List[int]) -> Dict[str, Any]:
    """Fetch fixture data (status, goals) for a list of fixture IDs.

    Returns same shape as api_football_service.fetch_fixtures_by_ids_meta():
        {"fixtures": [...], "api_calls": int, "rate_limited": bool, "api_error": ...}
    """
    if DATA_SOURCE_MODE == "api_football":
        return af_service.fetch_fixtures_by_ids_meta(fixture_ids)

    # free_tier mode: look up teams from DB, then fetch fresh scores from football-data.org
    if not fixture_ids:
        return {"fixtures": [], "api_calls": 0, "rate_limited": False, "api_error": None}

    db_path = _get_db_path()
    fixtures_out: List[Dict[str, Any]] = []

    # Group fixture_ids by league_id so we fetch each league's schedule once
    league_fixtures: Dict[int, List[Dict[str, Any]]] = {}
    try:
        with sqlite3.connect(db_path) as conn:
            placeholders = ",".join("?" for _ in fixture_ids)
            rows = conn.execute(
                f"SELECT fixture_id, league_id, home_team, away_team FROM fixtures_results WHERE fixture_id IN ({placeholders})",
                list(fixture_ids),
            ).fetchall()
    except Exception as exc:
        logger.error("fetch_fixtures_by_ids: DB lookup failed: %s", exc)
        return {
            "fixtures": [],
            "api_calls": 0,
            "rate_limited": False,
            "api_error": {"reason": "db_error", "detail": str(exc)},
        }

    fixture_info: Dict[int, Dict[str, Any]] = {}
    for row in rows:
        fid, lid, home, away = int(row[0]), int(row[1]), row[2], row[3]
        fixture_info[fid] = {"league_id": lid, "home_team": home, "away_team": away}
        league_fixtures.setdefault(lid, []).append(fixture_info[fid])

    # Fetch schedule per league from football-data.org
    from backend.league_registry import LEAGUES

    for league_id, _ in league_fixtures.items():
        league_cfg = LEAGUES.get(league_id)
        if not league_cfg:
            continue

        try:
            client = _get_fdo_client(league_id)
            all_fixtures = client.get_fixtures()
        except Exception as exc:
            logger.error("fetch_fixtures_by_ids: football-data.org failed for league %s: %s", league_id, exc)
            continue

        # Build a lookup by normalized team names for this league
        for fdo_fix in all_fixtures:
            fdo_home = fdo_fix.get("teams", {}).get("home", {}).get("name", "")
            fdo_away = fdo_fix.get("teams", {}).get("away", {}).get("name", "")
            fdo_home_norm = _normalize_team_name(fdo_home)
            fdo_away_norm = _normalize_team_name(fdo_away)

            # Try to match against our fixture_ids for this league
            for fid, info in fixture_info.items():
                if info["league_id"] != league_id:
                    continue
                if fid in {f.get("fixture", {}).get("id") for f in fixtures_out}:
                    continue  # already matched

                db_home_norm = _normalize_team_name(info["home_team"])
                db_away_norm = _normalize_team_name(info["away_team"])

                if (db_home_norm in fdo_home_norm or fdo_home_norm in db_home_norm) and \
                   (db_away_norm in fdo_away_norm or fdo_away_norm in db_away_norm):
                    # Matched — build API-Football compatible fixture dict
                    status_short = fdo_fix.get("fixture", {}).get("status", {}).get("short", "NS")
                    goals = fdo_fix.get("goals", {})
                    fixtures_out.append({
                        "fixture": {
                            "id": fid,
                            "date": fdo_fix.get("fixture", {}).get("date"),
                            "status": {"short": status_short},
                        },
                        "teams": fdo_fix.get("teams", {}),
                        "goals": goals,
                    })
                    break

    return {
        "fixtures": fixtures_out,
        "api_calls": 0,
        "rate_limited": False,
        "api_error": None,
    }


def get_fixture_statistics(
    fixture_id: int,
    home_api_id: Optional[int] = None,
    away_api_id: Optional[int] = None,
) -> Optional[List[Dict[str, Any]]]:
    """
    Fetch fixture statistics. Returns list of team stat blocks compatible with
    fixture_statistics_service.ingest_statistics_for_fixture().
    """
    if DATA_SOURCE_MODE == "api_football":
        data, _, _ = af_service._request_json("fixtures/statistics", {"fixture": fixture_id})
        response = data.get("response", []) if isinstance(data, dict) else []
        return response if response else None

    # free_tier mode: use football-data.org (no advanced stats on free tier)
    if not home_api_id or not away_api_id:
        logger.warning("get_fixture_statistics: missing home_api_id/away_api_id for free tier")
        return None

    try:
        league_id = _resolve_fixture_league_id(fixture_id) or _DEFAULT_LEAGUE_ID
        client = _get_fdo_client(league_id)
        return client.get_match_statistics(home_api_id=home_api_id, away_api_id=away_api_id)
    except Exception as exc:
        logger.error("get_fixture_statistics free_tier failed: %s", exc)
        return None
