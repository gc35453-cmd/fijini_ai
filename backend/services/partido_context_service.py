from __future__ import annotations

import json
import logging
from typing import Any, Dict, Optional

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.league_registry import LEAGUES
from backend.models import Partido

logger = logging.getLogger(__name__)

_REQUIRED_STATS_KEYS = (
    "liga_id",
    "goles_promedio",
    "goles_contra_promedio",
    "posesion",
    "win_rate",
    "tiros_promedio",
    "form_factor",
    "amarillas",
)


def _safe_float(value: Any, default: float) -> float:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return float(default)
    if out != out:  # NaN guard
        return float(default)
    return out


def _table_missing_fixtures_results(exc: Exception) -> bool:
    msg = str(exc).lower()
    return "no such table" in msg and "fixtures_results" in msg


def _infer_league_id(liga: Optional[str]) -> Optional[int]:
    name = str(liga or "").strip().lower()
    if not name:
        return None
    for lid, meta in LEAGUES.items():
        if meta["name"].lower() in name or name in meta["name"].lower():
            return lid
    return None


def _is_complete_stats(stats: Dict[str, Any]) -> bool:
    if not stats:
        return False
    for key in _REQUIRED_STATS_KEYS:
        if key not in stats:
            return False
        value = stats.get(key)
        if value is None:
            return False
    return True


def _merge_stats(
    existing: Dict[str, Any],
    computed: Dict[str, Any],
    league_id: Optional[int],
) -> Dict[str, Any]:
    out = dict(existing or {})

    for key, value in computed.items():
        if key not in out or out.get(key) in (None, ""):
            out[key] = value

    liga_default = float(league_id if league_id is not None else 1)
    goles_default = _safe_float(out.get("goles"), 1.0)
    tiros_default = _safe_float(out.get("tiros"), 8.0)

    out["liga_id"] = _safe_float(out.get("liga_id"), liga_default)
    out["goles_promedio"] = _safe_float(out.get("goles_promedio"), goles_default)
    out["goles_contra_promedio"] = _safe_float(out.get("goles_contra_promedio"), 1.0)
    out["posesion"] = _safe_float(out.get("posesion"), 50.0)
    out["win_rate"] = _safe_float(out.get("win_rate"), 0.5)
    out["tiros_promedio"] = _safe_float(out.get("tiros_promedio"), tiros_default)
    out["form_factor"] = _safe_float(out.get("form_factor"), 0.5)
    out["amarillas"] = _safe_float(out.get("amarillas"), 0.0)

    out["goles"] = _safe_float(out.get("goles"), out["goles_promedio"])
    out["tiros"] = _safe_float(out.get("tiros"), out["tiros_promedio"])

    return out


def _load_team_stats_from_fixtures_results(
    db: Session,
    team_name: str,
    league_id: Optional[int],
    lookback: int,
) -> Dict[str, Any]:
    if not team_name:
        return {}

    base_sql = """
        SELECT
            home_team,
            away_team,
            goals_home,
            goals_away
        FROM fixtures_results
        WHERE status = 'FT'
          AND (home_team = :team_name OR away_team = :team_name)
    """
    params: Dict[str, Any] = {
        "team_name": str(team_name).strip(),
        "limit": max(1, int(lookback)),
    }

    if league_id is not None:
        base_sql += " AND league_id = :league_id"
        params["league_id"] = int(league_id)

    base_sql += """
        ORDER BY kickoff_utc DESC
        LIMIT :limit
    """

    try:
        rows = db.execute(text(base_sql), params).mappings().all()
    except SQLAlchemyError as exc:
        if _table_missing_fixtures_results(exc):
            return {}
        raise

    played = 0
    goals_for = 0.0
    goals_against = 0.0
    wins = 0
    points = 0

    for row in rows:
        gh = row.get("goals_home")
        ga = row.get("goals_away")
        if gh is None or ga is None:
            continue

        gh_i = int(gh)
        ga_i = int(ga)

        is_home = str(row.get("home_team") or "").strip() == team_name
        gf = gh_i if is_home else ga_i
        gc = ga_i if is_home else gh_i

        played += 1
        goals_for += float(gf)
        goals_against += float(gc)

        if gf > gc:
            wins += 1
            points += 3
        elif gf == gc:
            points += 1

    if played <= 0:
        return {}

    avg_for = goals_for / played
    avg_against = goals_against / played
    win_rate = wins / played
    form_factor = points / (played * 3)

    return {
        "liga_id": float(league_id if league_id is not None else 1),
        "goles_promedio": round(avg_for, 4),
        "goles_contra_promedio": round(avg_against, 4),
        "posesion": 50.0,
        "win_rate": round(win_rate, 4),
        "tiros_promedio": 8.0,
        "form_factor": round(form_factor, 4),
        "amarillas": 0.0,
        "goles": round(avg_for, 4),
        "tiros": 8.0,
    }


def ensure_partido_stats(
    db: Session,
    partido: Partido,
    lookback: int = 8,
) -> Dict[str, Any]:
    local_current = partido.stats_local_dict
    away_current = partido.stats_visitante_dict

    local_complete = _is_complete_stats(local_current)
    away_complete = _is_complete_stats(away_current)

    if local_complete and away_complete:
        return {
            "updated": False,
            "local_complete": True,
            "away_complete": True,
            "source": "existing",
        }

    league_id = _infer_league_id(partido.liga)

    local_computed = (
        {}
        if local_complete
        else _load_team_stats_from_fixtures_results(
            db=db,
            team_name=str(partido.equipo_local or "").strip(),
            league_id=league_id,
            lookback=lookback,
        )
    )
    away_computed = (
        {}
        if away_complete
        else _load_team_stats_from_fixtures_results(
            db=db,
            team_name=str(partido.equipo_visitante or "").strip(),
            league_id=league_id,
            lookback=lookback,
        )
    )

    local_merged = _merge_stats(local_current, local_computed, league_id)
    away_merged = _merge_stats(away_current, away_computed, league_id)

    updated = local_merged != local_current or away_merged != away_current
    if updated:
        partido.stats_local = json.dumps(local_merged, ensure_ascii=False)
        partido.stats_visitante = json.dumps(away_merged, ensure_ascii=False)
        db.add(partido)
        db.commit()
        db.refresh(partido)

    source = "fixtures_results"
    if not local_computed and not away_computed:
        source = "defaults"

    logger.info(
        "ensure_partido_stats partido_id=%s updated=%s source=%s local_complete=%s away_complete=%s",
        partido.id,
        updated,
        source,
        _is_complete_stats(local_merged),
        _is_complete_stats(away_merged),
    )

    return {
        "updated": updated,
        "local_complete": _is_complete_stats(local_merged),
        "away_complete": _is_complete_stats(away_merged),
        "source": source,
    }
