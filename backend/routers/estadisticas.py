# backend/routers/estadisticas.py
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from backend import models, schemas, database
from typing import List
import json

router = APIRouter(prefix="/estadisticas", tags=["Estadísticas"])

@router.get("/partidos", response_model=List[schemas.PartidoResponse])
def listar_partidos(db: Session = Depends(database.get_db)):
    """
    Devuelve la lista de partidos almacenados en la base de datos,
    convirtiendo los campos JSON guardados como texto a diccionario.
    """
    import json
    from backend import models

    partidos = db.query(models.Partido).all()
    resultados = []

    for p in partidos:
        resultados.append({
            "id": p.id,
            "match_id": getattr(p, "match_id", None),
            "equipo_local": p.equipo_local,
            "equipo_visitante": p.equipo_visitante,
            "liga": p.liga,
            "fecha": getattr(p, "fecha", None),
            "stats_local": json.loads(p.stats_local or "{}"),
            "stats_visitante": json.loads(p.stats_visitante or "{}")
        })

    return resultados


@router.get("/partidos/{id}", response_model=schemas.PartidoResponse)
def obtener_partido(id: int, db: Session = Depends(database.get_db)):
    partido = db.query(models.Partido).filter(models.Partido.id == id).first()
    if not partido:
        raise HTTPException(status_code=404, detail="Partido no encontrado")
    return partido

@router.post("/partidos", response_model=schemas.PartidoResponse)
def crear_partido(partido: schemas.PartidoCreate, db: Session = Depends(database.get_db)):
    """
    Crea un nuevo partido en la base de datos y devuelve su información.
    Corrige los tipos de stats_local y stats_visitante (de texto a dict).
    """
    from sqlalchemy.orm import Session
    import json
    from backend import models

    nuevo_partido = models.Partido(
        equipo_local=partido.equipo_local,
        equipo_visitante=partido.equipo_visitante,
        liga=partido.liga,
        stats_local=json.dumps(partido.stats_local or {}),
        stats_visitante=json.dumps(partido.stats_visitante or {})
    )

    db.add(nuevo_partido)
    db.commit()
    db.refresh(nuevo_partido)

    # Convertir los strings JSON guardados a dict antes de devolver
    return {
        "id": nuevo_partido.id,
        "match_id": getattr(nuevo_partido, "match_id", None),
        "equipo_local": nuevo_partido.equipo_local,
        "equipo_visitante": nuevo_partido.equipo_visitante,
        "liga": nuevo_partido.liga,
        "fecha": getattr(nuevo_partido, "fecha", None),
        "stats_local": json.loads(nuevo_partido.stats_local or "{}"),
        "stats_visitante": json.loads(nuevo_partido.stats_visitante or "{}")
    }
