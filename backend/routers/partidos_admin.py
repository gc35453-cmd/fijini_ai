# backend/routers/estadisticas.py
from typing import List, Dict, Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError
from backend import models, schemas, database
from backend.deps.auth import require_admin
import json

router = APIRouter(
    prefix="/partidos-admin",
    tags=["Partidos (admin)"],
    dependencies=[Depends(require_admin)],
)


def _partido_to_response(partido: models.Partido) -> Dict[str, Any]:
    """
    Convierte un objeto Partido de SQLAlchemy en la estructura esperada
    por PartidoResponse, normalizando los campos JSON.
    """
    return {
        "id": partido.id,
        "match_id": partido.match_id,
        "equipo_local": partido.equipo_local,
        "equipo_visitante": partido.equipo_visitante,
        "liga": partido.liga,
        "fecha": partido.fecha,
        # usamos las propiedades del modelo que ya devuelven dict
        "stats_local": partido.stats_local_dict,
        "stats_visitante": partido.stats_visitante_dict,
    }


@router.get("/partidos", response_model=List[schemas.PartidoResponse])
def listar_partidos(db: Session = Depends(database.get_db)):
    """
    Devuelve la lista de partidos almacenados en la base de datos.
    Los campos stats_local y stats_visitante se devuelven como diccionarios.
    """
    partidos = db.query(models.Partido).all()
    return [_partido_to_response(p) for p in partidos]


@router.get("/partidos/{id}", response_model=schemas.PartidoResponse)
def obtener_partido(id: int, db: Session = Depends(database.get_db)):
    """
    Devuelve un partido por ID o 404 si no existe.
    """
    partido = (
        db.query(models.Partido)
        .filter(models.Partido.id == id)
        .first()
    )
    if not partido:
        raise HTTPException(status_code=404, detail="Partido no encontrado")
    return _partido_to_response(partido)


@router.post("/partidos", response_model=schemas.PartidoResponse)
def crear_partido(
    partido: schemas.PartidoCreate,
    db: Session = Depends(database.get_db),
):
    nuevo_partido = models.Partido(
        match_id=partido.match_id,
        equipo_local=partido.equipo_local,
        equipo_visitante=partido.equipo_visitante,
        liga=partido.liga,
        fecha=partido.fecha,
        stats_local=json.dumps(partido.stats_local or {}),
        stats_visitante=json.dumps(partido.stats_visitante or {}),
    )

    db.add(nuevo_partido)

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        # Si quieres, puedes chequear si el problema es por match_id duplicado específicamente.
        raise HTTPException(
            status_code=409,
            detail="Ya existe un partido con ese match_id.",
        )

    db.refresh(nuevo_partido)
    return _partido_to_response(nuevo_partido)
