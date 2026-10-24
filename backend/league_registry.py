"""Central registry of supported leagues."""
from __future__ import annotations

import os
from datetime import date
from typing import Dict, Any

LEAGUES: Dict[int, Dict[str, Any]] = {
    78: {
        "name": "Bundesliga",
        "country": "Germany",
        "sport_key": "soccer_germany_bundesliga",
        "fbref_key": "GER-Bundesliga",
        "fdo_code": "BL1",
    },
    39: {
        "name": "Premier League",
        "country": "England",
        "sport_key": "soccer_epl",
        "fbref_key": "ENG-Premier League",
        "fdo_code": "PL",
    },
    140: {
        "name": "La Liga",
        "country": "Spain",
        "sport_key": "soccer_spain_la_liga",
        "fbref_key": "ESP-La Liga",
        "fdo_code": "PD",
    },
    135: {
        "name": "Serie A",
        "country": "Italy",
        "sport_key": "soccer_italy_serie_a",
        "fbref_key": "ITA-Serie A",
        "fdo_code": "SA",
    },
    88: {
        "name": "Eredivisie",
        "country": "Netherlands",
        "sport_key": "soccer_netherlands_eredivisie",
        "fbref_key": "NED-Eredivisie",
        "fdo_code": "DED",
    },
    61: {
        "name": "Ligue 1",
        "country": "France",
        "sport_key": "soccer_france_ligue_one",
        "fbref_key": "FRA-Ligue 1",
        "fdo_code": "FL1",
    },
    71: {
        "name": "Brasileirão",
        "country": "Brazil",
        "sport_key": "soccer_brazil_serie_a",
        "fbref_key": "BRA-Série A",
        "fdo_code": None,
        "calendar_year": True,  # season = calendar year (Mar-Dec), not cross-year
    },
    203: {
        "name": "Süper Lig",
        "country": "Turkey",
        "sport_key": "soccer_turkey_super_league",
        "fbref_key": "TUR-Süper Lig",
        "fdo_code": "T1",
    },
    94: {
        "name": "Primeira Liga",
        "country": "Portugal",
        "sport_key": "soccer_portugal_primeira_liga",
        "fbref_key": "POR-Primeira Liga",
        "fdo_code": "P1",
    },
    144: {
        "name": "Jupiler Pro League",
        "country": "Belgium",
        "sport_key": "soccer_belgium_first_div",
        "fbref_key": "BEL-Jupiler Pro League",
        "fdo_code": None,
    },
    179: {
        "name": "Premiership",
        "country": "Scotland",
        "sport_key": "soccer_spl",
        "fbref_key": "SCO-Premiership",
        "fdo_code": None,
    },
}

DEFAULT_LEAGUE_ID = 78


def get_league(league_id: int) -> Dict[str, Any]:
    """Return league metadata or raise KeyError."""
    return LEAGUES[league_id]


def league_name(league_id: int) -> str:
    return LEAGUES[league_id]["name"]


def resolve_season(league_id: int, *, reference_date: date | None = None) -> int:
    """Return the correct API-Football season for a league.

    European cross-year leagues (Aug-May): season = year the season started.
      e.g. 2025-26 season → season=2025.
    Calendar-year leagues like Brasileirão (Mar-Dec): season = current year.

    The env var SEASON is used as the base for cross-year leagues.
    """
    base_season = int(os.getenv("SEASON", "2025"))
    meta = LEAGUES.get(league_id, {})
    if not meta.get("calendar_year"):
        return base_season
    ref = reference_date or date.today()
    return ref.year
