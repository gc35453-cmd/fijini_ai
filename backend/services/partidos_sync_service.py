from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List
import logging

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.models import Partido

logger = logging.getLogger(__name__)

BUNDESLIGA_LEAGUE_ID = 78
BUNDESLIGA_LABEL = "Bundesliga"


def _parse_kickoff_utc(value: Any) -> datetime | None:
    if value is None:
        return None
    raw = str(value).strip()
    if not raw:
        return None
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
        if parsed.tzinfo is not None:
            # Normalize to naive UTC to match SQLite DATETIME roundtrip.
            parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
        return parsed.replace(microsecond=0)
    except ValueError:
        return None


def _fetch_bundesliga_fixture_rows(db: Session, limit: int = 2000) -> List[Dict[str, Any]]:
    stmt = text(
        """
        SELECT
            fixture_id,
            league_id,
            season,
            kickoff_utc,
            home_team,
            away_team,
            status
        FROM fixtures_results
        WHERE league_id = :league_id
        ORDER BY kickoff_utc DESC
        LIMIT :limit
        """
    )
    rows = db.execute(
        stmt,
        {"league_id": int(BUNDESLIGA_LEAGUE_ID), "limit": int(limit)},
    ).mappings().all()
    return [dict(r) for r in rows]


def has_bundesliga_fixtures_results(db: Session) -> bool:
    try:
        row = db.execute(
            text("SELECT 1 FROM fixtures_results WHERE league_id = :league_id LIMIT 1"),
            {"league_id": int(BUNDESLIGA_LEAGUE_ID)},
        ).first()
        return row is not None
    except SQLAlchemyError as exc:
        msg = str(exc).lower()
        if "no such table" in msg and "fixtures_results" in msg:
            return False
        raise


def sync_bundesliga_fixtures_to_partidos(db: Session, limit: int = 2000) -> Dict[str, int]:
    try:
        rows = _fetch_bundesliga_fixture_rows(db=db, limit=limit)
    except SQLAlchemyError as exc:
        msg = str(exc).lower()
        if "no such table" in msg and "fixtures_results" in msg:
            logger.info("fixtures_results table not available; skip Bundesliga sync.")
            return {"fixtures_seen": 0, "inserted": 0, "updated": 0, "skipped": 0}
        raise

    inserted = 0
    updated = 0
    skipped = 0

    try:
        for item in rows:
            match_id = str(item.get("fixture_id") or "").strip()
            home_team = str(item.get("home_team") or "").strip()
            away_team = str(item.get("away_team") or "").strip()
            kickoff_dt = _parse_kickoff_utc(item.get("kickoff_utc"))

            if not match_id or not home_team or not away_team:
                skipped += 1
                continue

            partido = db.query(Partido).filter(Partido.match_id == match_id).first()
            if partido is None and kickoff_dt is not None:
                partido = (
                    db.query(Partido)
                    .filter(Partido.equipo_local == home_team)
                    .filter(Partido.equipo_visitante == away_team)
                    .filter(Partido.fecha == kickoff_dt)
                    .first()
                )

            if partido is None:
                db.add(
                    Partido(
                        match_id=match_id,
                        equipo_local=home_team,
                        equipo_visitante=away_team,
                        liga=BUNDESLIGA_LABEL,
                        fecha=kickoff_dt,
                    )
                )
                inserted += 1
                continue

            changed = False
            if partido.match_id != match_id:
                partido.match_id = match_id
                changed = True
            if partido.equipo_local != home_team:
                partido.equipo_local = home_team
                changed = True
            if partido.equipo_visitante != away_team:
                partido.equipo_visitante = away_team
                changed = True
            if kickoff_dt is not None and partido.fecha != kickoff_dt:
                partido.fecha = kickoff_dt
                changed = True
            if (partido.liga or "").strip() != BUNDESLIGA_LABEL:
                partido.liga = BUNDESLIGA_LABEL
                changed = True

            if changed:
                updated += 1

        if inserted > 0 or updated > 0:
            db.commit()
    except Exception:
        db.rollback()
        raise

    return {
        "fixtures_seen": len(rows),
        "inserted": inserted,
        "updated": updated,
        "skipped": skipped,
    }
