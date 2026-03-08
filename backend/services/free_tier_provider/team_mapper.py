"""
Mapper for translating team names from FBref and 1xBet
into the official FIJINI (API-Football) team ID.
"""

from typing import Dict, Optional

# API-Football team IDs — Bundesliga
BUNDESLIGA_TEAMS: Dict[str, int] = {
    "Bayern Munich": 157,
    "Dortmund": 165,
    "Stuttgart": 172,
    "Bayer Leverkusen": 168,
    "RB Leipzig": 173,
    "Eintracht Frankfurt": 169,
    "Hoffenheim": 167,
    "Freiburg": 160,
    "Wolfsburg": 161,
    "M'Gladbach": 163,
    "Heidenheim": 185,
    "Werder Bremen": 162,
    "Augsburg": 170,
    "Mainz 05": 164,
    "Bochum": 176,
    "Union Berlin": 182,
    "St. Pauli": 186,
    "Holstein Kiel": 188,
}

# API-Football team IDs — Premier League
PREMIER_LEAGUE_TEAMS: Dict[str, int] = {
    "Arsenal": 42,
    "Aston Villa": 66,
    "Bournemouth": 35,
    "Brentford": 55,
    "Brighton": 51,
    "Chelsea": 49,
    "Crystal Palace": 52,
    "Everton": 45,
    "Fulham": 36,
    "Ipswich": 57,
    "Leicester": 46,
    "Liverpool": 40,
    "Manchester City": 50,
    "Manchester United": 33,
    "Newcastle": 34,
    "Nottingham Forest": 65,
    "Southampton": 41,
    "Tottenham": 47,
    "West Ham": 48,
    "Wolves": 39,
}

# API-Football team IDs — La Liga
LA_LIGA_TEAMS: Dict[str, int] = {
    "Real Madrid": 541,
    "Barcelona": 529,
    "Atletico Madrid": 530,
    "Athletic Club": 531,
    "Real Sociedad": 548,
    "Real Betis": 543,
    "Villarreal": 533,
    "Osasuna": 727,
    "Sevilla": 536,
    "Celta Vigo": 538,
    "Getafe": 546,
    "Rayo Vallecano": 728,
    "Mallorca": 798,
    "Girona": 547,
    "Las Palmas": 532,
    "Alaves": 542,
    "Espanyol": 540,
    "Valencia": 532,
    "Valladolid": 720,
    "Leganes": 745,
}

# API-Football team IDs — Serie A
SERIE_A_TEAMS: Dict[str, int] = {
    "Inter": 505,
    "Napoli": 492,
    "Juventus": 496,
    "AC Milan": 489,
    "Atalanta": 499,
    "Lazio": 487,
    "Roma": 497,
    "Fiorentina": 502,
    "Bologna": 500,
    "Torino": 503,
    "Udinese": 494,
    "Monza": 1579,
    "Empoli": 511,
    "Cagliari": 490,
    "Genoa": 495,
    "Parma": 523,
    "Como": 895,
    "Verona": 504,
    "Lecce": 867,
    "Venezia": 517,
}

# API-Football team IDs — Eredivisie
EREDIVISIE_TEAMS: Dict[str, int] = {
    "Ajax": 194,
    "PSV": 197,
    "Feyenoord": 215,
    "AZ": 201,
    "FC Twente": 196,
    "FC Utrecht": 199,
    "SC Heerenveen": 200,
    "Sparta Rotterdam": 203,
    "Go Ahead Eagles": 202,
    "NEC": 198,
    "Heracles Almelo": 204,
    "FC Groningen": 195,
    "Fortuna Sittard": 205,
    "NAC Breda": 207,
    "PEC Zwolle": 206,
    "Willem II": 208,
    "RKC Waalwijk": 209,
    "Almere City": 1376,
}

# Backward-compatible alias
FBREF_TO_API_ID = BUNDESLIGA_TEAMS

# Variant names / abbreviations
FBREF_VARIANTS: Dict[str, int] = {
    # Bundesliga
    "Bor. Mönchengladbach": 163,
    "B. Mönchengladbach": 163,
    "Monchengladbach": 163,
    "B. Dortmund": 165,
    "Borussia Dortmund": 165,
    "Bayern": 157,
    "Leverkusen": 168,
    "Frankfurt": 169,
    "Werder": 162,
    "Mainz": 164,
    "FC St. Pauli": 186,
    "St Pauli": 186,
    # Premier League
    "Man City": 50,
    "Man United": 33,
    "Man Utd": 33,
    "Spurs": 47,
    "Nott'm Forest": 65,
    "Nott'ham Forest": 65,
    "Brighton and Hove Albion": 51,
    "Wolverhampton": 39,
    "Wolverhampton Wanderers": 39,
    "Newcastle United": 34,
    "Leicester City": 46,
    "Ipswich Town": 57,
    "West Ham United": 48,
    # La Liga
    "Atlético Madrid": 530,
    "Atletico": 530,
    "Betis": 543,
    "Sociedad": 548,
    "Athletic Bilbao": 531,
    "Celta": 538,
    "Rayo": 728,
    "Alavés": 542,
    # Serie A
    "Internazionale": 505,
    "Inter Milan": 505,
    "Milan": 489,
    "Hellas Verona": 504,
    "Como 1907": 895,
    # football-data.org variants (Bundesliga)
    "FC Bayern München": 157,
    "FC Bayern Munich": 157,
    "TSG 1899 Hoffenheim": 167,
    "TSG Hoffenheim": 167,
    "Borussia Mönchengladbach": 163,
    "SC Freiburg": 160,
    "VfL Wolfsburg": 161,
    "VfB Stuttgart": 172,
    "1. FC Union Berlin": 182,
    "1. FC Heidenheim 1846": 185,
    "1. FC Heidenheim": 185,
    "FC Augsburg": 170,
    "1. FSV Mainz 05": 164,
    "FSV Mainz 05": 164,
    "SV Werder Bremen": 162,
    "VfL Bochum 1848": 176,
    "VfL Bochum": 176,
    "FC St. Pauli 1910": 186,
    "Holstein Kiel": 188,
    # football-data.org variants (Premier League)
    "Arsenal FC": 42,
    "Aston Villa FC": 66,
    "AFC Bournemouth": 35,
    "Brentford FC": 55,
    "Brighton & Hove Albion FC": 51,
    "Chelsea FC": 49,
    "Crystal Palace FC": 52,
    "Everton FC": 45,
    "Fulham FC": 36,
    "Ipswich Town FC": 57,
    "Leicester City FC": 46,
    "Liverpool FC": 40,
    "Manchester City FC": 50,
    "Manchester United FC": 33,
    "Newcastle United FC": 34,
    "Nottingham Forest FC": 65,
    "Southampton FC": 41,
    "Tottenham Hotspur FC": 47,
    "West Ham United FC": 48,
    "Wolverhampton Wanderers FC": 39,
    # football-data.org variants (La Liga)
    "Club Atlético de Madrid": 530,
    "Athletic Club Bilbao": 531,
    "Real Sociedad de Fútbol": 548,
    "Real Betis Balompié": 543,
    "Villarreal CF": 533,
    "CA Osasuna": 727,
    "Sevilla FC": 536,
    "RC Celta de Vigo": 538,
    "Getafe CF": 546,
    "Rayo Vallecano de Madrid": 728,
    "RCD Mallorca": 798,
    "Girona FC": 547,
    "UD Las Palmas": 532,
    "Deportivo Alavés": 542,
    "RCD Espanyol de Barcelona": 540,
    "Valencia CF": 532,
    "Real Valladolid CF": 720,
    "CD Leganés": 745,
    "FC Barcelona": 529,
    "Real Madrid CF": 541,
    # football-data.org variants (Eredivisie)
    "AFC Ajax": 194,
    "AZ Alkmaar": 201,
    "FC Twente '65": 196,
    "FC Twente Enschede": 196,
    "Feyenoord Rotterdam": 215,
    "SC Heerenveen": 200,
    "Go Ahead Eagles": 202,
    "Heracles Almelo": 204,
    "NAC Breda": 207,
    "PEC Zwolle": 206,
    "PSV Eindhoven": 197,
    "Sparta Rotterdam": 203,
    "FC Volendam": 1919,
    "Willem II Tilburg": 208,
    "RKC Waalwijk": 209,
    "Almere City FC": 1376,
    "Fortuna Sittard": 205,
    "FC Groningen": 195,
    "FC Utrecht": 199,
    "NEC Nijmegen": 198,
    "Telstar 1963": 1912,
    "SBV Excelsior": 670,
    # football-data.org variants (Serie A)
    "FC Internazionale Milano": 505,
    "SSC Napoli": 492,
    "Juventus FC": 496,
    "AC Milan": 489,
    "Atalanta BC": 499,
    "SS Lazio": 487,
    "AS Roma": 497,
    "ACF Fiorentina": 502,
    "Bologna FC 1909": 500,
    "Torino FC": 503,
    "Udinese Calcio": 494,
    "AC Monza": 1579,
    "Empoli FC": 511,
    "Cagliari Calcio": 490,
    "Genoa CFC": 495,
    "Parma Calcio 1913": 523,
    "Como 1907": 895,
    "Hellas Verona FC": 504,
    "US Lecce": 867,
    "Venezia FC": 517,
}

_MERGED_MAP = {
    **BUNDESLIGA_TEAMS,
    **PREMIER_LEAGUE_TEAMS,
    **LA_LIGA_TEAMS,
    **SERIE_A_TEAMS,
    **EREDIVISIE_TEAMS,
    **FBREF_VARIANTS,
}


def get_api_team_id(fbref_name: str) -> Optional[int]:
    """
    Returns the internal API-Football team_id given an FBref team name.
    """
    name = str(fbref_name).strip()
    return _MERGED_MAP.get(name)

# Reverse map: team_id → canonical name (prefer primary dicts over variants)
_REVERSE_MAP = {v: k for k, v in {**FBREF_VARIANTS, **EREDIVISIE_TEAMS, **SERIE_A_TEAMS, **LA_LIGA_TEAMS, **PREMIER_LEAGUE_TEAMS, **BUNDESLIGA_TEAMS}.items()}


def get_api_team_name(team_id: int) -> str:
    """
    Returns a standardized name for a team_id.
    """
    return _REVERSE_MAP.get(int(team_id), f"Team {team_id}")
