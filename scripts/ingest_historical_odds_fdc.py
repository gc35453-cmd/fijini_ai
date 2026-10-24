#!/usr/bin/env python3
"""Ingest historical Pinnacle odds from football-data.co.uk CSV files.

Downloads free CSV files containing match results and bookmaker odds,
matches them to existing fixtures in our database, and imports Pinnacle
opening + closing odds into the odds_snapshots table.

Supported markets:
  - Market 1 (1X2): PSH/PSD/PSA (opening), PSCH/PSCD/PSCA (closing)
  - Market 5 (O/U 2.5): P>2.5/P<2.5 (opening), PC>2.5/PC<2.5 (closing)
  - Market 31 (Asian Handicap): PAHH/PAHA/AHh (opening), PCAHH/PCAHA/AHCh (closing)

Usage:
  # Dry run (no DB writes)
  python scripts/ingest_historical_odds_fdc.py --dry-run

  # Single league + season
  python scripts/ingest_historical_odds_fdc.py --league-id 39 --season 2024

  # All leagues, all seasons (2020-2024)
  python scripts/ingest_historical_odds_fdc.py --all

  # Verbose logging
  python scripts/ingest_historical_odds_fdc.py --all -v
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import logging
import re
import sqlite3
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib.request import urlopen

# ---------------------------------------------------------------------------
# Ensure project root is on sys.path so imports resolve when run as a script.
# ---------------------------------------------------------------------------
_PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from backend.services.odds_snapshots_service import (
    compute_odds_hash,
    ensure_odds_snapshots_schema,
    persist_odds_snapshots,
)

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

BASE_URL = "https://www.football-data.co.uk/mmz4281/{season_code}/{div}.csv"

# football-data.co.uk division codes → our league IDs.
LEAGUE_DIV_MAP: Dict[int, str] = {
    39: "E0",    # Premier League
    78: "D1",    # Bundesliga
    140: "SP1",  # La Liga
    135: "I1",   # Serie A
    88: "N1",    # Eredivisie
    61: "F1",    # Ligue 1
    203: "T1",   # Süper Lig
    94: "P1",    # Primeira Liga
    144: "B1",   # Jupiler Pro League (Belgium)
    179: "SC0",  # Premiership (Scotland)
}

# Season year → football-data.co.uk season code (e.g., 2020 → "2021").
# Their code is last-two-digits of start year + last-two-digits of end year.
def _season_code(season_start: int) -> str:
    return f"{season_start % 100:02d}{(season_start + 1) % 100:02d}"


PINNACLE_BOOKMAKER_ID = 4
PINNACLE_BOOKMAKER_NAME = "Pinnacle"
SOURCE_OPENING = "pinnacle_fdc"
SOURCE_CLOSING = "pinnacle_fdc_close"

# ---------------------------------------------------------------------------
# Team name mapping: football-data.co.uk name → normalized form.
# Our DB names are matched via _normalize_team_name() + fuzzy matching.
# ---------------------------------------------------------------------------

# Maps football-data.co.uk team name → API-Football canonical name.
# Only entries that differ need to be listed; identical names match directly.
_FDC_TO_APIFOOTBALL: Dict[str, str] = {
    # Premier League
    "Man United": "Manchester United",
    "Man City": "Manchester City",
    "Nott'm Forest": "Nottingham Forest",
    "Sheffield United": "Sheffield Utd",
    # Bundesliga
    "Ein Frankfurt": "Eintracht Frankfurt",
    "Leverkusen": "Bayer Leverkusen",
    "M'gladbach": "Borussia Monchengladbach",
    "Schalke 04": "FC Schalke 04",
    "FC Koln": "1. FC Köln",
    "Koln": "1. FC Köln",
    "Bielefeld": "Arminia Bielefeld",
    "Hertha": "Hertha Berlin",
    "Greuther Furth": "SpVgg Greuther Furth",
    "Darmstadt": "SV Darmstadt 98",
    "St Pauli": "FC St. Pauli",
    "Hamburg": "Hamburger SV",
    # La Liga
    "Ath Bilbao": "Athletic Club",
    "Ath Madrid": "Atletico Madrid",
    "Betis": "Real Betis",
    "Celta": "Celta Vigo",
    "Sociedad": "Real Sociedad",
    "Espanol": "Espanyol",
    "Vallecano": "Rayo Vallecano",
    "Granada": "Granada CF",
    # Serie A
    "Milan": "AC Milan",
    "Roma": "AS Roma",
    "Verona": "Hellas Verona",
    # Eredivisie
    "Nijmegen": "NEC Nijmegen",
    "For Sittard": "Fortuna Sittard",
    "Zwolle": "PEC Zwolle",
    "Waalwijk": "RKC Waalwijk",
    "Den Haag": "ADO Den Haag",
    "FC Emmen": "Emmen",
    # Jupiler Pro League (Belgium)
    "Club Brugge": "Club Brugge KV",
    "Mechelen": "KV Mechelen",
    "Westerlo": "KVC Westerlo",
    "Oud-Heverlee Leuven": "OH Leuven",
    "St Truiden": "St. Truiden",
    "St. Gilloise": "Union St. Gilloise",
    "Standard": "Standard Liege",
    "RWD Molenbeek": "RWDM",
    "Waasland-Beveren": "SK Beveren",
    # Premiership (Scotland)
    "Hearts": "Heart Of Midlothian",
    "St Johnstone": "ST Johnstone",
    "St Mirren": "ST Mirren",
}

# Build reverse lookup for matching: normalized DB name → DB name.
_STRIP_PREFIXES = re.compile(
    r"^(fc |sc |vfl |vfb |sv |1\. fc |fsv |spvgg |ado |rk?c |pec |sbv )",
    re.IGNORECASE,
)


def _normalize_team_name(name: str) -> str:
    """Normalize a team name for fuzzy matching."""
    n = name.strip().lower()
    # Replace special chars.
    n = n.replace("'", "").replace("ö", "o").replace("ü", "u").replace("é", "e")
    # Normalize common city name variants (English ↔ German).
    n = n.replace("munich", "munchen")
    # Strip common prefixes.
    n = _STRIP_PREFIXES.sub("", n).strip()
    return n


def _match_team_name(
    fdc_name: str,
    db_teams: Dict[str, str],
) -> Optional[str]:
    """Match a football-data.co.uk team name to a DB team name.

    Args:
        fdc_name: Team name from the CSV.
        db_teams: Mapping of normalized_name → original DB name.

    Returns:
        The original DB name, or None if no match found.
    """
    # 1. Direct mapping.
    mapped = _FDC_TO_APIFOOTBALL.get(fdc_name)
    if mapped:
        norm = _normalize_team_name(mapped)
        if norm in db_teams:
            return db_teams[norm]
        # Try substring match with the mapped name.
        for db_norm, db_orig in db_teams.items():
            if norm in db_norm or db_norm in norm:
                return db_orig

    # 2. Exact normalized match.
    fdc_norm = _normalize_team_name(fdc_name)
    if fdc_norm in db_teams:
        return db_teams[fdc_norm]

    # 3. Substring match.
    for db_norm, db_orig in db_teams.items():
        if fdc_norm in db_norm or db_norm in fdc_norm:
            return db_orig

    # 4. First-word match (for short names like "Inter", "Mainz").
    fdc_first = fdc_norm.split()[0] if fdc_norm else ""
    if len(fdc_first) >= 4:  # Avoid matching on very short tokens.
        for db_norm, db_orig in db_teams.items():
            db_first = db_norm.split()[0] if db_norm else ""
            if fdc_first == db_first:
                return db_orig

    return None


# ---------------------------------------------------------------------------
# CSV download & parsing
# ---------------------------------------------------------------------------


def download_csv(league_id: int, season: int) -> str:
    """Download a CSV file from football-data.co.uk and return its text."""
    div = LEAGUE_DIV_MAP[league_id]
    code = _season_code(season)
    url = BASE_URL.format(season_code=code, div=div)
    log.info("Downloading %s", url)
    with urlopen(url, timeout=30) as resp:
        raw = resp.read()
    # Try UTF-8 first, fall back to latin-1.
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("latin-1")


def parse_csv_rows(csv_text: str) -> List[Dict[str, str]]:
    """Parse CSV text into a list of dicts (one per match row)."""
    reader = csv.DictReader(io.StringIO(csv_text))
    rows = []
    for row in reader:
        # Skip empty/padding rows.
        if not row.get("HomeTeam") and not row.get("Home"):
            continue
        rows.append(dict(row))
    return rows


def _parse_csv_date(date_str: str) -> Optional[str]:
    """Parse DD/MM/YYYY or DD/MM/YY to ISO YYYY-MM-DD."""
    for fmt in ("%d/%m/%Y", "%d/%m/%y"):
        try:
            return datetime.strptime(date_str.strip(), fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return None


def _safe_float(value: Any) -> Optional[float]:
    """Convert a value to float, returning None on failure."""
    if value is None or str(value).strip() == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# Fixture matching
# ---------------------------------------------------------------------------


def load_fixtures_for_league(
    conn: sqlite3.Connection,
    league_id: int,
    season: int,
) -> Dict[str, List[Dict[str, Any]]]:
    """Load fixtures grouped by date (YYYY-MM-DD) for a league+season.

    Returns: {date_str: [{fixture_id, home_team, away_team, kickoff_utc}, ...]}
    """
    # Season N in football-data = our season N (API-Football uses the start year).
    # But also check N+1 since some leagues span calendar years.
    rows = conn.execute(
        """
        SELECT fixture_id, home_team, away_team, kickoff_utc
        FROM fixtures_results
        WHERE league_id = ? AND season IN (?, ?)
        ORDER BY kickoff_utc
        """,
        (league_id, season, season + 1),
    ).fetchall()

    by_date: Dict[str, List[Dict[str, Any]]] = {}
    for fid, home, away, kickoff in rows:
        date_key = kickoff[:10]  # YYYY-MM-DD
        by_date.setdefault(date_key, []).append({
            "fixture_id": fid,
            "home_team": home,
            "away_team": away,
            "kickoff_utc": kickoff,
        })
    return by_date


def match_fixture(
    csv_row: Dict[str, str],
    fixtures_by_date: Dict[str, List[Dict[str, Any]]],
    db_teams: Dict[str, str],
) -> Optional[Dict[str, Any]]:
    """Match a CSV row to a DB fixture.

    Returns the fixture dict or None.
    """
    date_str = _parse_csv_date(csv_row.get("Date", ""))
    if not date_str:
        return None

    home_fdc = csv_row.get("HomeTeam") or csv_row.get("Home", "")
    away_fdc = csv_row.get("AwayTeam") or csv_row.get("Away", "")

    # Resolve FDC name to a normalized form for comparison.
    home_db = _match_team_name(home_fdc, db_teams)
    away_db = _match_team_name(away_fdc, db_teams)

    if not home_db or not away_db:
        return None

    # Use normalized comparison since DB may have multiple variants
    # for the same team (e.g., "Dortmund" vs "Borussia Dortmund").
    home_norm = _normalize_team_name(home_db)
    away_norm = _normalize_team_name(away_db)

    def _team_matches(fix_team: str, target_norm: str) -> bool:
        fn = _normalize_team_name(fix_team)
        return fn == target_norm or fn in target_norm or target_norm in fn

    # Search on the exact date and ±1 day (timezone edge cases).
    for delta in (0, -1, 1):
        try:
            shifted = (
                datetime.strptime(date_str, "%Y-%m-%d") + timedelta(days=delta)
            ).strftime("%Y-%m-%d")
        except ValueError:
            continue
        candidates = fixtures_by_date.get(shifted, [])
        for fix in candidates:
            if _team_matches(fix["home_team"], home_norm) and _team_matches(fix["away_team"], away_norm):
                return fix

    return None


# ---------------------------------------------------------------------------
# Odds row builders
# ---------------------------------------------------------------------------


def build_odds_rows(
    csv_row: Dict[str, str],
    fixture_id: int,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Build opening and closing odds rows from a CSV row.

    Returns: (opening_rows, closing_rows)
    """
    opening: List[Dict[str, Any]] = []
    closing: List[Dict[str, Any]] = []

    home_team = csv_row.get("HomeTeam") or csv_row.get("Home", "")
    away_team = csv_row.get("AwayTeam") or csv_row.get("Away", "")

    raw_context = json.dumps({
        "source": "football-data.co.uk",
        "home": home_team,
        "away": away_team,
        "date": csv_row.get("Date", ""),
    })

    # --- Market 1: Match Winner (1X2) ---
    psh = _safe_float(csv_row.get("PSH"))
    psd = _safe_float(csv_row.get("PSD"))
    psa = _safe_float(csv_row.get("PSA"))

    if psh and psd and psa:
        for odds, sk, ps in [
            (psh, "home", "Home"),
            (psd, "draw", "Draw"),
            (psa, "away", "Away"),
        ]:
            opening.append({
                "fixture_id": fixture_id,
                "market_id": 1,
                "market_key": "match_1x2",
                "line": None,
                "selection_key": sk,
                "provider_selection": ps,
                "bookmaker_id": PINNACLE_BOOKMAKER_ID,
                "bookmaker_name": PINNACLE_BOOKMAKER_NAME,
                "odds": odds,
                "source": SOURCE_OPENING,
                "raw_json": raw_context,
            })

    psch = _safe_float(csv_row.get("PSCH"))
    pscd = _safe_float(csv_row.get("PSCD"))
    psca = _safe_float(csv_row.get("PSCA"))

    if psch and pscd and psca:
        for odds, sk, ps in [
            (psch, "home", "Home"),
            (pscd, "draw", "Draw"),
            (psca, "away", "Away"),
        ]:
            closing.append({
                "fixture_id": fixture_id,
                "market_id": 1,
                "market_key": "match_1x2",
                "line": None,
                "selection_key": sk,
                "provider_selection": ps,
                "bookmaker_id": PINNACLE_BOOKMAKER_ID,
                "bookmaker_name": PINNACLE_BOOKMAKER_NAME,
                "odds": odds,
                "source": SOURCE_CLOSING,
                "raw_json": raw_context,
            })

    # --- Market 5: Goals Over/Under 2.5 ---
    p_over = _safe_float(csv_row.get("P>2.5"))
    p_under = _safe_float(csv_row.get("P<2.5"))

    if p_over and p_under:
        for odds, sk, ps in [
            (p_over, "over", "Over 2.5"),
            (p_under, "under", "Under 2.5"),
        ]:
            opening.append({
                "fixture_id": fixture_id,
                "market_id": 5,
                "market_key": "ou_2_5",
                "line": 2.5,
                "selection_key": sk,
                "provider_selection": ps,
                "bookmaker_id": PINNACLE_BOOKMAKER_ID,
                "bookmaker_name": PINNACLE_BOOKMAKER_NAME,
                "odds": odds,
                "source": SOURCE_OPENING,
                "raw_json": raw_context,
            })

    pc_over = _safe_float(csv_row.get("PC>2.5"))
    pc_under = _safe_float(csv_row.get("PC<2.5"))

    if pc_over and pc_under:
        for odds, sk, ps in [
            (pc_over, "over", "Over 2.5"),
            (pc_under, "under", "Under 2.5"),
        ]:
            closing.append({
                "fixture_id": fixture_id,
                "market_id": 5,
                "market_key": "ou_2_5",
                "line": 2.5,
                "selection_key": sk,
                "provider_selection": ps,
                "bookmaker_id": PINNACLE_BOOKMAKER_ID,
                "bookmaker_name": PINNACLE_BOOKMAKER_NAME,
                "odds": odds,
                "source": SOURCE_CLOSING,
                "raw_json": raw_context,
            })

    # --- Market 31: Asian Handicap ---
    ah_line = _safe_float(csv_row.get("AHh"))
    pahh = _safe_float(csv_row.get("PAHH"))
    paha = _safe_float(csv_row.get("PAHA"))

    if ah_line is not None and pahh and paha:
        for odds, sk, side_sign in [
            (pahh, "home", ah_line),
            (paha, "away", -ah_line),
        ]:
            ps = f"{'Home' if sk == 'home' else 'Away'} {side_sign:+.2g}"
            opening.append({
                "fixture_id": fixture_id,
                "market_id": 31,
                "market_key": "asian_handicap",
                "line": ah_line,
                "selection_key": sk,
                "provider_selection": ps,
                "bookmaker_id": PINNACLE_BOOKMAKER_ID,
                "bookmaker_name": PINNACLE_BOOKMAKER_NAME,
                "odds": odds,
                "source": SOURCE_OPENING,
                "raw_json": raw_context,
            })

    ahc_line = _safe_float(csv_row.get("AHCh"))
    pcahh = _safe_float(csv_row.get("PCAHH"))
    pcaha = _safe_float(csv_row.get("PCAHA"))

    if ahc_line is not None and pcahh and pcaha:
        for odds, sk, side_sign in [
            (pcahh, "home", ahc_line),
            (pcaha, "away", -ahc_line),
        ]:
            ps = f"{'Home' if sk == 'home' else 'Away'} {side_sign:+.2g}"
            closing.append({
                "fixture_id": fixture_id,
                "market_id": 31,
                "market_key": "asian_handicap",
                "line": ahc_line,
                "selection_key": sk,
                "provider_selection": ps,
                "bookmaker_id": PINNACLE_BOOKMAKER_ID,
                "bookmaker_name": PINNACLE_BOOKMAKER_NAME,
                "odds": odds,
                "source": SOURCE_CLOSING,
                "raw_json": raw_context,
            })

    return opening, closing


# ---------------------------------------------------------------------------
# Main ingestion logic
# ---------------------------------------------------------------------------


def ingest_league_season(
    conn: sqlite3.Connection,
    league_id: int,
    season: int,
    *,
    dry_run: bool = False,
) -> Dict[str, int]:
    """Ingest historical odds for one league + season.

    Returns summary stats dict.
    """
    stats = {
        "csv_rows": 0,
        "matched": 0,
        "unmatched": 0,
        "opening_inserted": 0,
        "closing_inserted": 0,
        "skipped_no_odds": 0,
    }

    # Download CSV.
    try:
        csv_text = download_csv(league_id, season)
    except Exception as exc:
        log.error("Failed to download CSV for league %s season %s: %s", league_id, season, exc)
        return stats

    csv_rows = parse_csv_rows(csv_text)
    stats["csv_rows"] = len(csv_rows)
    log.info("Parsed %d rows from CSV (league %s, season %s)", len(csv_rows), league_id, season)

    # Load DB fixtures for matching.
    fixtures_by_date = load_fixtures_for_league(conn, league_id, season)
    total_fixtures = sum(len(v) for v in fixtures_by_date.values())
    log.info("Loaded %d DB fixtures for matching", total_fixtures)

    # Build normalized team name lookup from DB.
    db_teams: Dict[str, str] = {}
    for fixtures in fixtures_by_date.values():
        for fix in fixtures:
            for team in (fix["home_team"], fix["away_team"]):
                norm = _normalize_team_name(team)
                if norm not in db_teams:
                    db_teams[norm] = team

    # Match and build odds rows.
    all_opening: List[Dict[str, Any]] = []
    all_closing: List[Dict[str, Any]] = []
    unmatched_teams: Dict[str, int] = {}

    for csv_row in csv_rows:
        fixture = match_fixture(csv_row, fixtures_by_date, db_teams)
        if fixture is None:
            stats["unmatched"] += 1
            home = csv_row.get("HomeTeam") or csv_row.get("Home", "?")
            away = csv_row.get("AwayTeam") or csv_row.get("Away", "?")
            key = f"{home} vs {away}"
            unmatched_teams[key] = unmatched_teams.get(key, 0) + 1
            continue

        stats["matched"] += 1
        opening, closing_rows = build_odds_rows(csv_row, fixture["fixture_id"])

        if not opening and not closing_rows:
            stats["skipped_no_odds"] += 1
            continue

        # Use fixture kickoff as captured_at for opening odds.
        # For closing, use kickoff - 5 min to represent pre-match close.
        kickoff = fixture["kickoff_utc"]
        all_opening.extend(opening)
        all_closing.extend(closing_rows)

    log.info(
        "Matched %d/%d fixtures, %d opening rows, %d closing rows",
        stats["matched"], stats["csv_rows"], len(all_opening), len(all_closing),
    )

    if unmatched_teams:
        top_unmatched = sorted(unmatched_teams.items(), key=lambda x: -x[1])[:10]
        log.warning("Top unmatched: %s", top_unmatched)

    if dry_run:
        log.info("[DRY RUN] Would insert %d opening + %d closing rows", len(all_opening), len(all_closing))
        return stats

    # Persist to DB.
    ensure_odds_snapshots_schema(conn)

    if all_opening:
        # Use a generic timestamp for historical data.
        result = persist_odds_snapshots(
            conn=conn,
            rows=all_opening,
            captured_at_utc="2020-01-01T00:00:00Z",  # Placeholder; actual data is historical.
            is_closing=False,
        )
        stats["opening_inserted"] = result.get("inserted", 0) + result.get("updated", 0)
        log.info("Opening odds: %s", result)

    if all_closing:
        result = persist_odds_snapshots(
            conn=conn,
            rows=all_closing,
            captured_at_utc="2020-01-01T00:00:00Z",
            is_closing=True,
        )
        stats["closing_inserted"] = result.get("inserted", 0) + result.get("updated", 0)
        log.info("Closing odds: %s", result)

    conn.commit()
    return stats


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest historical Pinnacle odds from football-data.co.uk")
    parser.add_argument("--league-id", type=int, help="Single league ID to process")
    parser.add_argument("--season", type=int, help="Single season start year (e.g., 2024 for 2024/25)")
    parser.add_argument("--all", action="store_true", help="Process all leagues × seasons 2020-2024")
    parser.add_argument("--dry-run", action="store_true", help="Download and match but don't write to DB")
    parser.add_argument("-v", "--verbose", action="store_true", help="Verbose logging")
    parser.add_argument("--db", default="database/avenor.db", help="SQLite database path")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)-8s %(name)s — %(message)s",
    )

    if args.all:
        leagues = list(LEAGUE_DIV_MAP.keys())
        seasons = list(range(2020, 2025))
    elif args.league_id and args.season:
        leagues = [args.league_id]
        seasons = [args.season]
    else:
        parser.error("Specify --all or both --league-id and --season")

    conn = sqlite3.connect(args.db, timeout=20)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    grand_total = {
        "csv_rows": 0,
        "matched": 0,
        "unmatched": 0,
        "opening_inserted": 0,
        "closing_inserted": 0,
    }

    for league_id in leagues:
        if league_id not in LEAGUE_DIV_MAP:
            log.error("Unknown league ID: %s", league_id)
            continue
        for season in seasons:
            log.info("=" * 60)
            log.info("Processing league %s season %s/%s", league_id, season, season + 1)
            log.info("=" * 60)
            stats = ingest_league_season(conn, league_id, season, dry_run=args.dry_run)
            for k in grand_total:
                grand_total[k] += stats.get(k, 0)

    conn.close()

    log.info("=" * 60)
    log.info("GRAND TOTAL: %s", grand_total)
    match_rate = (
        grand_total["matched"] / grand_total["csv_rows"] * 100
        if grand_total["csv_rows"]
        else 0
    )
    log.info("Match rate: %.1f%%", match_rate)
    log.info("=" * 60)


if __name__ == "__main__":
    main()
