"""Betfair Exchange API client for odds retrieval.

Provides authenticated access to Betfair Exchange pre-match odds via
``betfairlightweight``.  Designed for pipeline integration — captures
back/lay odds and stores them in ``odds_snapshots``.

Auth: cert-based login (non-interactive) for automated pipeline use,
with interactive fallback for development/testing.

Environment variables:
    BETFAIR_APP_KEY      Application key (delayed or live)
    BETFAIR_USERNAME     Betfair account username
    BETFAIR_PASSWORD     Betfair account password
    BETFAIR_CERT_PATH    Path to SSL .crt file
    BETFAIR_KEY_PATH     Path to SSL .key file
"""

from __future__ import annotations

import logging
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

import betfairlightweight
from betfairlightweight import filters as bf_filters

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Betfair bookmaker ID in our system (distinct from 1xBet=11, Pinnacle=4)
# ---------------------------------------------------------------------------
BETFAIR_BOOKMAKER_ID = 100
BETFAIR_BOOKMAKER_NAME = "Betfair Exchange"
BETFAIR_SOURCE = "betfair_exchange"

# ---------------------------------------------------------------------------
# Betfair event type ID for soccer
# ---------------------------------------------------------------------------
SOCCER_EVENT_TYPE_ID = "1"

# ---------------------------------------------------------------------------
# Mapping: Betfair competition IDs → our league IDs
# Populated lazily via discover_competition_mapping() or set manually.
# ---------------------------------------------------------------------------
COMPETITION_TO_LEAGUE: Dict[int, int] = {}

# Known Betfair competition names (exact) → our league IDs
# Use exact names to avoid false positives (e.g., "Estonian Premier League").
_LEAGUE_NAME_EXACT: Dict[str, int] = {
    "german bundesliga": 78,
    "english premier league": 39,
    "spanish la liga": 140,
    "italian serie a": 135,
    "dutch eredivisie": 88,
    "french ligue 1": 61,
    "brazilian serie a": 71,
    "turkish super lig": 203,
    "portuguese primeira liga": 94,
}

# ---------------------------------------------------------------------------
# Mapping: Betfair market type codes → our market IDs
# ---------------------------------------------------------------------------
MARKET_TYPE_TO_ID: Dict[str, int] = {
    # --- Match result ---
    "MATCH_ODDS": 1,              # 1X2
    # --- Goals Over/Under ---
    "OVER_UNDER_05": 5,           # Goals O/U 0.5
    "OVER_UNDER_15": 5,           # Goals O/U 1.5
    "OVER_UNDER_25": 5,           # Goals O/U 2.5
    "OVER_UNDER_35": 5,           # Goals O/U 3.5
    "OVER_UNDER_45": 5,           # Goals O/U 4.5
    "OVER_UNDER_55": 5,           # Goals O/U 5.5
    "OVER_UNDER_65": 5,           # Goals O/U 6.5
    "OVER_UNDER_75": 5,           # Goals O/U 7.5
    "OVER_UNDER_85": 5,           # Goals O/U 8.5
    # --- BTTS / DC ---
    "BOTH_TEAMS_TO_SCORE": 8,     # BTTS
    "DOUBLE_CHANCE": 10,          # Double Chance
    # --- Asian Handicap (line comes from runner.handicap, not market type) ---
    "ASIAN_HANDICAP": 31,
    # --- Corners Over/Under ---
    "OVER_UNDER_55_CORNR": 45,    # Corners O/U 5.5
    "OVER_UNDER_85_CORNR": 45,    # Corners O/U 8.5
    "OVER_UNDER_95_CORNR": 45,    # Corners O/U 9.5
    "OVER_UNDER_105_CORNR": 45,   # Corners O/U 10.5
    "OVER_UNDER_115_CORNR": 45,   # Corners O/U 11.5
    "OVER_UNDER_135_CORNR": 45,   # Corners O/U 13.5
    # --- Cards/Bookings Over/Under ---
    "OVER_UNDER_25_CARDS": 80,    # Cards O/U 2.5
    "OVER_UNDER_35_CARDS": 80,    # Cards O/U 3.5
    "OVER_UNDER_45_CARDS": 80,    # Cards O/U 4.5
    "OVER_UNDER_65_CARDS": 80,    # Cards O/U 6.5
    # NOTE: CORNER_ODDS, BOOKING_ODDS, CORNER_MATCH_BET, BOOKING_MATCH_BET,
    # SENDING_OFF are 3-way or yes/no markets — NOT Over/Under.  Excluded
    # because they don't match our M45 (Corners O/U) or M80 (Cards O/U).
}

# O/U line extraction from market type code
# Betfair encodes lines as concatenated digits: OVER_UNDER_25 → 2.5,
# OVER_UNDER_105_CORNR → 10.5.  Last digit is always the decimal part.
import re as _re
_OU_DIGITS_PATTERN = _re.compile(r"OVER_UNDER_(\d+?)(\d)(?:_CORNR|_CARDS)?$")


def _extract_line(market_type: str) -> Optional[float]:
    """Extract the O/U line from the Betfair market type code."""
    m = _OU_DIGITS_PATTERN.match(market_type)
    if m:
        whole = m.group(1) or "0"
        frac = m.group(2)
        return float(f"{whole}.{frac}")
    return None


# Betfair market types we want to fetch
TARGET_MARKET_TYPES: List[str] = list(MARKET_TYPE_TO_ID.keys())


# ---------------------------------------------------------------------------
# Client singleton
# ---------------------------------------------------------------------------
_CLIENT: Optional[betfairlightweight.APIClient] = None


def _get_client() -> betfairlightweight.APIClient:
    """Return (and cache) an authenticated Betfair API client.

    Skips proactive session validation — the pipeline step wraps all calls
    in try/except so an expired session surfaces as a caught exception and
    the step returns ``"warning"`` without blocking the rest of the pipeline.
    """
    global _CLIENT
    if _CLIENT is not None:
        return _CLIENT

    app_key = os.getenv("BETFAIR_APP_KEY", "").strip()
    username = os.getenv("BETFAIR_USERNAME", "").strip()
    password = os.getenv("BETFAIR_PASSWORD", "").strip()
    cert_path_raw = os.getenv("BETFAIR_CERT_PATH", "").strip()
    key_path_raw = os.getenv("BETFAIR_KEY_PATH", "").strip()

    if not app_key or not username or not password:
        raise RuntimeError("BETFAIR_APP_KEY, BETFAIR_USERNAME, BETFAIR_PASSWORD required")

    # Resolve to absolute paths so the session does not depend on CWD.
    # betfairlightweight scans the directory passed via ``certs=`` for any
    # .crt/.key files, so passing an absolute directory is what matters.
    cert_path = os.path.abspath(cert_path_raw) if cert_path_raw else ""
    key_path = os.path.abspath(key_path_raw) if key_path_raw else ""
    cert_dir = os.path.dirname(cert_path) if cert_path else None
    has_certs = bool(
        cert_dir
        and os.path.isfile(cert_path)
        and os.path.isfile(key_path)
    )

    client = betfairlightweight.APIClient(
        username=username,
        password=password,
        app_key=app_key,
        certs=cert_dir if has_certs else None,
    )

    if has_certs:
        client.login()
        logger.info("Betfair cert-based login OK")
    else:
        client.login_interactive()
        logger.info("Betfair interactive login OK (no certs)")

    _CLIENT = client
    return client


def logout() -> None:
    """Explicitly logout and clear cached client."""
    global _CLIENT
    if _CLIENT is not None:
        try:
            _CLIENT.logout()
        except Exception:
            pass
        _CLIENT = None


# ---------------------------------------------------------------------------
# Competition → League mapping
# ---------------------------------------------------------------------------

def discover_competition_mapping(
    league_ids: Optional[List[int]] = None,
) -> Dict[int, int]:
    """Query Betfair for football competitions and map to our league IDs.

    Uses fuzzy name matching against ``_LEAGUE_NAME_HINTS``.
    Returns ``{betfair_competition_id: our_league_id}``.
    """
    client = _get_client()
    competitions = client.betting.list_competitions(
        filter=bf_filters.market_filter(event_type_ids=[SOCCER_EVENT_TYPE_ID]),
    )

    mapping: Dict[int, int] = {}
    for comp in competitions:
        comp_name = (comp.competition.name or "").strip().lower()
        comp_id = int(comp.competition.id)
        matched_lid = _LEAGUE_NAME_EXACT.get(comp_name)
        if matched_lid is not None:
            if league_ids and matched_lid not in league_ids:
                continue
            mapping[comp_id] = matched_lid

    COMPETITION_TO_LEAGUE.update(mapping)
    logger.info(
        "Betfair competition mapping: %d competitions → %d leagues matched",
        len(competitions), len(mapping),
    )
    return mapping


def get_league_id_for_competition(competition_id: int) -> Optional[int]:
    """Resolve a Betfair competition ID to our league ID."""
    return COMPETITION_TO_LEAGUE.get(int(competition_id))


# ---------------------------------------------------------------------------
# Selection key normalization
# ---------------------------------------------------------------------------

def _normalize_selection_key(
    market_type: str, runner_name: str, market_id_ours: int,
) -> Tuple[str, Optional[str]]:
    """Convert Betfair runner name to (selection_key, provider_selection).

    Returns the normalized key used in ``odds_snapshots`` and the raw
    provider label.
    """
    raw = runner_name.strip()
    lower = raw.lower()

    if market_id_ours == 1:  # Match Odds
        if lower == "the draw" or lower == "draw":
            return "draw", "Draw"
        # Betfair uses team names; we map to home/away positionally
        # Caller must handle positional mapping
        return lower, raw

    if market_id_ours == 8:  # BTTS
        if "yes" in lower:
            return "yes", "Yes"
        if "no" in lower:
            return "no", "No"

    if market_id_ours == 10:  # Double Chance
        norm = lower.replace(" or ", "_").replace("/", "_").replace(" ", "_")
        if "home" in norm and "draw" in norm:
            return "home_draw", "Home/Draw"
        if "home" in norm and "away" in norm:
            return "home_away", "Home/Away"
        if "draw" in norm and "away" in norm:
            return "draw_away", "Draw/Away"

    if market_id_ours in (5, 45, 80):  # O/U markets
        if "over" in lower:
            return "over", raw
        if "under" in lower:
            return "under", raw

    return lower, raw



# ---------------------------------------------------------------------------
# Core odds fetcher
# ---------------------------------------------------------------------------

def fetch_prematch_odds(
    fixture_ids: Optional[List[int]] = None,
    league_ids: Optional[List[int]] = None,
    hours_ahead: int = 48,
) -> List[Dict[str, Any]]:
    """Fetch pre-match exchange odds for upcoming football matches.

    Returns a list of dicts ready for ``odds_snapshots`` insertion::

        {
            "fixture_id": int | None,     # our fixture_id (if matched)
            "betfair_event_id": int,
            "betfair_market_id": str,
            "market_id": int,             # our market ID
            "market_type": str,           # Betfair market type code
            "line": float | None,
            "selection_key": str,
            "provider_selection": str,
            "odds": float,                # best back price
            "lay_odds": float | None,     # best lay price
            "home_team": str | None,
            "away_team": str | None,
            "league_id": int | None,
            "kickoff_utc": str | None,
            "competition_id": int | None,
            "competition_name": str | None,
        }
    """
    client = _get_client()

    now = datetime.now(timezone.utc)
    end = now + timedelta(hours=hours_ahead)

    # Always filter by our mapped competitions to avoid TOO_MUCH_DATA errors.
    all_comp_ids = [
        str(comp_id)
        for comp_id, lid in COMPETITION_TO_LEAGUE.items()
        if not league_ids or lid in league_ids
    ]
    if not all_comp_ids:
        logger.warning("No Betfair competitions mapped. Call discover_competition_mapping() first.")
        return []

    # Fetch per-competition to stay within Betfair data limits.
    catalogues = []
    time_range = {
        "from": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "to": end.strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    for comp_id in all_comp_ids:
        try:
            batch = client.betting.list_market_catalogue(
                filter=bf_filters.market_filter(
                    event_type_ids=[SOCCER_EVENT_TYPE_ID],
                    market_type_codes=TARGET_MARKET_TYPES,
                    competition_ids=[comp_id],
                    market_start_time=time_range,
                ),
                market_projection=["RUNNER_DESCRIPTION", "EVENT", "COMPETITION", "MARKET_START_TIME", "MARKET_DESCRIPTION"],
                max_results=200,
                sort="FIRST_TO_START",
            )
            catalogues.extend(batch)
        except Exception as exc:
            logger.warning("Betfair catalogue fetch failed for comp_id=%s: %s", comp_id, exc)

    if not catalogues:
        logger.info("Betfair: no markets found for the given filters")
        return []

    # Batch fetch prices (max 40 market IDs per call for listMarketBook)
    BATCH_SIZE = 40
    market_ids_all = [cat.market_id for cat in catalogues]
    catalogue_by_id = {cat.market_id: cat for cat in catalogues}

    all_books: Dict[str, Any] = {}
    for i in range(0, len(market_ids_all), BATCH_SIZE):
        batch_ids = market_ids_all[i : i + BATCH_SIZE]
        books = client.betting.list_market_book(
            market_ids=batch_ids,
            price_projection=bf_filters.price_projection(
                price_data=["EX_BEST_OFFERS"],
            ),
        )
        for book in books:
            all_books[book.market_id] = book

    # Build result rows
    results: List[Dict[str, Any]] = []
    for market_id_bf, book in all_books.items():
        cat = catalogue_by_id.get(market_id_bf)
        if not cat:
            continue

        market_type = cat.description.market_type if cat.description else None
        if not market_type or market_type not in MARKET_TYPE_TO_ID:
            continue

        our_market_id = MARKET_TYPE_TO_ID[market_type]
        line = _extract_line(market_type)

        event_name = cat.event.name if cat.event else ""
        event_id = int(cat.event.id) if cat.event else None
        kickoff = cat.market_start_time.isoformat().replace("+00:00", "Z") if cat.market_start_time else None

        comp_id = int(cat.competition.id) if cat.competition else None
        comp_name = cat.competition.name if cat.competition else None
        league_id = get_league_id_for_competition(comp_id) if comp_id else None

        # Parse home/away from event name ("Team A v Team B")
        home_team, away_team = None, None
        if " v " in event_name:
            parts = event_name.split(" v ", 1)
            home_team = parts[0].strip()
            away_team = parts[1].strip()

        # Runner metadata from catalogue
        runner_names: Dict[int, str] = {}
        runner_sort: Dict[int, int] = {}
        for r in (cat.runners or []):
            sid = r.selection_id
            runner_names[sid] = r.runner_name
            sp = getattr(r, "sort_priority", None)
            if sp is not None and sid not in runner_sort:
                runner_sort[sid] = int(sp)

        for runner in book.runners:
            if runner.status != "ACTIVE":
                continue
            name = runner_names.get(runner.selection_id, "")

            # Per-runner line: for AH use runner.handicap, otherwise market type
            effective_line = line

            if our_market_id == 31:
                # Asian Handicap: line comes from runner metadata, selection
                # from sort_priority (1=home, 2=away).
                hc = getattr(runner, "handicap", None)
                if hc is None:
                    continue
                effective_line = float(hc)
                sp = runner_sort.get(runner.selection_id)
                if sp == 1:
                    sel_key = "home_cover"
                    provider_sel = f"{name} ({effective_line:+g})"
                elif sp == 2:
                    sel_key = "away_cover"
                    provider_sel = f"{name} ({effective_line:+g})"
                else:
                    continue  # can't determine home/away
            else:
                sel_key, provider_sel = _normalize_selection_key(
                    market_type, name, our_market_id,
                )
                # For Match Odds, map to home/draw/away positionally
                if our_market_id == 1 and sel_key not in ("home", "draw", "away"):
                    if home_team and sel_key == home_team.lower():
                        sel_key = "home"
                        provider_sel = "Home"
                    elif away_team and sel_key == away_team.lower():
                        sel_key = "away"
                        provider_sel = "Away"

            back_price = runner.ex.available_to_back[0].price if runner.ex.available_to_back else None
            lay_price = runner.ex.available_to_lay[0].price if runner.ex.available_to_lay else None

            if back_price is None or back_price <= 1.0:
                continue

            results.append({
                "betfair_event_id": event_id,
                "betfair_market_id": market_id_bf,
                "market_id": our_market_id,
                "market_type": market_type,
                "line": effective_line,
                "selection_key": sel_key,
                "provider_selection": provider_sel,
                "odds": float(back_price),
                "lay_odds": float(lay_price) if lay_price else None,
                "home_team": home_team,
                "away_team": away_team,
                "league_id": league_id,
                "kickoff_utc": kickoff,
                "competition_id": comp_id,
                "competition_name": comp_name,
            })

    logger.info(
        "Betfair: fetched %d price rows across %d markets (%d catalogues)",
        len(results), len(all_books), len(catalogues),
    )
    return results


# ---------------------------------------------------------------------------
# Fixture matching: Betfair event → our fixture_id
# ---------------------------------------------------------------------------

def _normalize_team(name: str) -> str:
    """Lowercase, strip common suffixes, collapse whitespace."""
    n = name.strip().lower()
    for suffix in (" fc", " sc", " cf", " ac", " afc"):
        if n.endswith(suffix):
            n = n[: -len(suffix)].rstrip()
    return " ".join(n.split())


def match_betfair_to_fixtures(
    conn: "sqlite3.Connection",
    betfair_rows: List[Dict[str, Any]],
) -> Dict[Tuple[str, str], int]:
    """Build a mapping from (home_team, away_team) → fixture_id.

    Matches Betfair event names to ``fixtures_results`` using team name
    fuzzy matching within the same league and kickoff date window.
    Returns ``{(bf_home_lower, bf_away_lower): fixture_id}``.
    """
    import sqlite3 as _sqlite3

    # Collect unique (home, away, league_id) from Betfair rows
    bf_matches: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for r in betfair_rows:
        if not r.get("home_team") or not r.get("away_team"):
            continue
        key = (_normalize_team(r["home_team"]), _normalize_team(r["away_team"]))
        if key not in bf_matches:
            bf_matches[key] = r

    if not bf_matches:
        return {}

    # Load upcoming fixtures from DB
    league_ids = {r["league_id"] for r in bf_matches.values() if r.get("league_id")}
    if not league_ids:
        return {}

    placeholders = ",".join("?" for _ in league_ids)
    prev_row_factory = conn.row_factory
    conn.row_factory = _sqlite3.Row
    try:
        db_rows = conn.execute(
            f"""
            SELECT fixture_id, home_team, away_team, league_id, kickoff_utc
            FROM fixtures_results
            WHERE league_id IN ({placeholders})
              AND UPPER(COALESCE(status, '')) NOT IN ('FT', 'AET', 'PEN')
            ORDER BY kickoff_utc ASC
            """,
            list(league_ids),
        ).fetchall()
    finally:
        conn.row_factory = prev_row_factory

    # Build DB lookup: (normalized_home, normalized_away) → (fixture_id, league_id)
    db_lookup: Dict[Tuple[str, str], Tuple[int, int]] = {}
    for row in db_rows:
        h = _normalize_team(str(row["home_team"] or ""))
        a = _normalize_team(str(row["away_team"] or ""))
        if h and a:
            db_lookup[(h, a)] = (int(row["fixture_id"]), int(row["league_id"]))

    # Match: exact → substring containment (with league cross-check)
    result: Dict[Tuple[str, str], int] = {}
    for bf_key in bf_matches:
        bf_h, bf_a = bf_key
        bf_league_id = bf_matches[bf_key].get("league_id")

        # Exact match
        if bf_key in db_lookup:
            fid, db_lid = db_lookup[bf_key]
            result[bf_key] = fid
            continue

        # Substring containment (e.g., "Napoli" matches "SSC Napoli")
        # Enforce same league to prevent cross-league false positives.
        for (db_h, db_a), (fid, db_lid) in db_lookup.items():
            if bf_league_id is not None and db_lid != bf_league_id:
                continue
            if (bf_h in db_h or db_h in bf_h) and (bf_a in db_a or db_a in bf_a):
                result[bf_key] = fid
                break

    logger.info(
        "Betfair fixture matching: %d/%d events matched to fixture_ids",
        len(result), len(bf_matches),
    )
    return result


# ---------------------------------------------------------------------------
# Persist Betfair odds to odds_snapshots
# ---------------------------------------------------------------------------

def persist_betfair_odds(
    conn: "sqlite3.Connection",
    betfair_rows: List[Dict[str, Any]],
    captured_at_utc: str,
) -> Dict[str, int]:
    """Match Betfair odds to fixtures and persist to ``odds_snapshots``.

    Returns summary dict with counts.
    """
    from backend.services.odds_snapshots_service import (
        MARKET_KEYS_BY_ID,
        persist_odds_snapshots,
    )

    fixture_map = match_betfair_to_fixtures(conn, betfair_rows)

    snapshot_rows: List[Dict[str, Any]] = []
    unmatched = 0

    for r in betfair_rows:
        home = r.get("home_team") or ""
        away = r.get("away_team") or ""
        bf_key = (_normalize_team(home), _normalize_team(away))
        fixture_id = fixture_map.get(bf_key)
        if fixture_id is None:
            unmatched += 1
            continue

        market_id = r["market_id"]
        market_key = MARKET_KEYS_BY_ID.get(market_id, f"market_{market_id}")

        snapshot_rows.append({
            "fixture_id": fixture_id,
            "market_id": market_id,
            "market_key": market_key,
            "line": r.get("line"),
            "selection_key": r["selection_key"],
            "provider_selection": r.get("provider_selection") or r["selection_key"],
            "bookmaker_id": BETFAIR_BOOKMAKER_ID,
            "bookmaker_name": BETFAIR_BOOKMAKER_NAME,
            "odds": r["odds"],
            "source": BETFAIR_SOURCE,
            "raw_json": "{}",
        })

    if not snapshot_rows:
        return {
            "betfair_rows_fetched": len(betfair_rows),
            "fixture_matched": 0,
            "unmatched": unmatched,
            "inserted": 0,
            "updated": 0,
            "refreshed": 0,
        }

    result = persist_odds_snapshots(
        conn=conn,
        rows=snapshot_rows,
        captured_at_utc=captured_at_utc,
        is_closing=False,
    )
    conn.commit()

    return {
        "betfair_rows_fetched": len(betfair_rows),
        "fixture_matched": len(snapshot_rows),
        "unmatched": unmatched,
        **result,
    }
