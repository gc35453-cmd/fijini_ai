"""Routers for Analisis resources."""
from datetime import datetime
import csv
import io
import logging
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy import or_
from sqlalchemy.orm import Session

from backend import models, schemas
from backend.database import get_db

router = APIRouter(prefix="/analisis", tags=["Analisis"])
logger = logging.getLogger(__name__)


def _compute_confianza(analisis: models.Analisis) -> Optional[float]:
    probs = [
        analisis.probabilidad_local,
        analisis.probabilidad_empate,
        analisis.probabilidad_visitante,
    ]
    probs = [p for p in probs if p is not None]
    return max(probs) if probs else None


@router.get("/{analisis_id}", response_model=schemas.AnalisisDetalle)
def obtener_analisis_detalle(
    analisis_id: int, db: Session = Depends(get_db)
):
    analisis = (
        db.query(models.Analisis)
        .filter(models.Analisis.id == analisis_id)
        .first()
    )

    if not analisis:
        raise HTTPException(
            status_code=404,
            detail=f"Análisis con ID {analisis_id} no encontrado",
        )

    return analisis


@router.delete("/{analisis_id}", status_code=204)
def eliminar_analisis(
    analisis_id: int, db: Session = Depends(get_db)
):
    analisis = (
        db.query(models.Analisis)
        .filter(models.Analisis.id == analisis_id)
        .first()
    )

    if not analisis:
        raise HTTPException(
            status_code=404,
            detail=f"Análisis {analisis_id} no encontrado",
        )

    logger.info(
        "Eliminando análisis %s (partido_id=%s)",
        analisis_id,
        analisis.partido_id,
    )

    db.delete(analisis)
    db.commit()

    return Response(status_code=204)


@router.delete("/bulk", status_code=200)
def eliminar_analisis_masivo(
    ids: List[int], db: Session = Depends(get_db)
):
    if not ids:
        raise HTTPException(
            status_code=400,
            detail="Debes proporcionar al menos un ID para eliminar",
        )

    deleted_count = (
        db.query(models.Analisis)
        .filter(models.Analisis.id.in_(ids))
        .delete(synchronize_session=False)
    )
    db.commit()

    logger.info(
        "Eliminación masiva: %s análisis eliminados de %s solicitados",
        deleted_count,
        len(ids),
    )

    return {
        "eliminados": deleted_count,
        "ids_solicitados": len(ids),
        "ids": ids,
    }


@router.get("/exportar")
def exportar_analisis(
    formato: str = Query("csv", pattern="^(csv|json)$"),
    equipo: Optional[str] = None,
    fecha_desde: Optional[str] = None,
    fecha_hasta: Optional[str] = None,
    db: Session = Depends(get_db),
):
    query = db.query(models.Analisis)

    if equipo:
        query = query.join(
            models.Partido, models.Analisis.partido_id == models.Partido.id
        ).filter(
            or_(
                models.Partido.equipo_local.contains(equipo),
                models.Partido.equipo_visitante.contains(equipo),
            )
        )

    if fecha_desde:
        try:
            fecha_desde_dt = datetime.strptime(fecha_desde, "%Y-%m-%d")
            query = query.filter(models.Analisis.created_at >= fecha_desde_dt)
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail="Formato de fecha_desde inválido. Use YYYY-MM-DD",
            ) from exc

    if fecha_hasta:
        try:
            fecha_hasta_dt = datetime.strptime(fecha_hasta, "%Y-%m-%d")
            query = query.filter(models.Analisis.created_at <= fecha_hasta_dt)
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail="Formato de fecha_hasta inválido. Use YYYY-MM-DD",
            ) from exc

    analisis_list = (
        query.order_by(models.Analisis.created_at.desc()).all()
    )

    if formato == "csv":
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(
            [
                "ID",
                "Fecha",
                "Partido",
                "Prob_Local",
                "Prob_Empate",
                "Prob_Visitante",
                "Confianza",
                "Kelly",
                "Recomendacion",
            ]
        )

        for analisis in analisis_list:
            partido = analisis.partido
            confianza = _compute_confianza(analisis)
            writer.writerow(
                [
                    analisis.id,
                    analisis.created_at.strftime("%Y-%m-%d %H:%M:%S")
                    if analisis.created_at
                    else "",
                    (
                        f"{partido.equipo_local} vs {partido.equipo_visitante}"
                        if partido
                        else "-"
                    ),
                    f"{(analisis.probabilidad_local or 0):.2%}",
                    f"{(analisis.probabilidad_empate or 0):.2%}",
                    f"{(analisis.probabilidad_visitante or 0):.2%}",
                    f"{(confianza or 0):.2%}" if confianza is not None else "",
                    analisis.kelly_stake or 0,
                    analisis.recomendacion or "",
                ]
            )

        output.seek(0)
        filename = (
            f"fijini_analisis_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
        )
        return StreamingResponse(
            iter([output.getvalue()]),
            media_type="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": f"attachment; filename={filename}"
            },
        )

    data = []
    for analisis in analisis_list:
        partido = analisis.partido
        confianza = _compute_confianza(analisis)
        data.append(
            {
                "id": analisis.id,
                "created_at": analisis.created_at.isoformat()
                if analisis.created_at
                else None,
                "partido": {
                    "id": partido.id,
                    "equipo_local": partido.equipo_local,
                    "equipo_visitante": partido.equipo_visitante,
                }
                if partido
                else None,
                "probabilidades": {
                    "local": analisis.probabilidad_local,
                    "empate": analisis.probabilidad_empate,
                    "visitante": analisis.probabilidad_visitante,
                },
                "confianza": confianza,
                "kelly_stake": analisis.kelly_stake,
                "recomendacion": analisis.recomendacion,
            }
        )

    return JSONResponse(
        content={
            "total": len(data),
            "filtros": {
                "equipo": equipo,
                "fecha_desde": fecha_desde,
                "fecha_hasta": fecha_hasta,
            },
            "analisis": data,
        }
    )


@router.get("/stats/resumen")
def estadisticas_globales(db: Session = Depends(get_db)):
    total_analisis = db.query(models.Analisis).count()

    if total_analisis == 0:
        return {
            "total_analisis": 0,
            "confianza_promedio": 0,
            "kelly_promedio": 0,
            "recomendaciones": {},
            "top_equipos": [],
        }

    analisis_recientes = (
        db.query(models.Analisis)
        .order_by(models.Analisis.created_at.desc())
        .limit(100)
        .all()
    )

    recomendaciones = {}
    equipos_count = {}
    confianza_acumulada = 0
    confianza_registros = 0
    kelly_acumulado = 0

    for analisis in analisis_recientes:
        rec = analisis.recomendacion or "sin recomendacion"
        recomendaciones[rec] = recomendaciones.get(rec, 0) + 1

        partido = analisis.partido
        if partido:
            if partido.equipo_local:
                equipos_count[partido.equipo_local] = (
                    equipos_count.get(partido.equipo_local, 0) + 1
                )
            if partido.equipo_visitante:
                equipos_count[partido.equipo_visitante] = (
                    equipos_count.get(partido.equipo_visitante, 0) + 1
                )

        confianza = _compute_confianza(analisis)
        if confianza is not None:
            confianza_acumulada += confianza
            confianza_registros += 1

        if analisis.kelly_stake:
            kelly_acumulado += analisis.kelly_stake

    top_equipos = sorted(
        equipos_count.items(), key=lambda item: item[1], reverse=True
    )[:10]

    confianza_promedio = (
        confianza_acumulada / confianza_registros
        if confianza_registros
        else 0
    )
    kelly_promedio = (
        kelly_acumulado / len(analisis_recientes)
        if analisis_recientes
        else 0
    )

    return {
        "total_analisis": total_analisis,
        "analisis_recientes": len(analisis_recientes),
        "confianza_promedio": round(confianza_promedio, 4),
        "kelly_promedio": round(kelly_promedio, 4),
        "recomendaciones": recomendaciones,
        "top_equipos": [
            {"equipo": equipo, "analisis": count}
            for equipo, count in top_equipos
        ],
    }


@router.get("/historial")
def obtener_historial(
    equipo: Optional[str] = None,
    fecha_desde: Optional[str] = None,
    fecha_hasta: Optional[str] = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=100),
    db: Session = Depends(get_db),
):
    query = db.query(models.Analisis)

    if equipo:
        query = query.join(
            models.Partido, models.Analisis.partido_id == models.Partido.id
        ).filter(
            or_(
                models.Partido.equipo_local.contains(equipo),
                models.Partido.equipo_visitante.contains(equipo),
            )
        )

    if fecha_desde:
        try:
            fecha_desde_dt = datetime.strptime(fecha_desde, "%Y-%m-%d")
            query = query.filter(models.Analisis.created_at >= fecha_desde_dt)
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail="Formato de fecha_desde inválido. Use YYYY-MM-DD",
            ) from exc

    if fecha_hasta:
        try:
            fecha_hasta_dt = datetime.strptime(fecha_hasta, "%Y-%m-%d")
            query = query.filter(models.Analisis.created_at <= fecha_hasta_dt)
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail="Formato de fecha_hasta inválido. Use YYYY-MM-DD",
            ) from exc

    total = query.count()
    offset = (page - 1) * page_size
    total_pages = (total + page_size - 1) // page_size if total else 1

    analisis_list = (
        query.order_by(models.Analisis.created_at.desc())
        .offset(offset)
        .limit(page_size)
        .all()
    )

    resultados = []
    for analisis in analisis_list:
        partido = analisis.partido
        confianza = _compute_confianza(analisis)
        resultados.append(
            {
                "id": analisis.id,
                "fecha": analisis.created_at.isoformat()
                if analisis.created_at
                else None,
                "local": partido.equipo_local if partido else None,
                "visitante": partido.equipo_visitante if partido else None,
                "probabilidades": {
                    "local": analisis.probabilidad_local,
                    "empate": analisis.probabilidad_empate,
                    "visitante": analisis.probabilidad_visitante,
                },
                "confianza": confianza,
                "kelly_stake": analisis.kelly_stake,
                "recomendacion": analisis.recomendacion,
            }
        )

    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": total_pages,
        "has_next": page < total_pages,
        "has_prev": page > 1,
        "analisis": resultados,
    }
