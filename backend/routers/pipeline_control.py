from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from backend import models
from backend.deps.auth import require_admin
from backend.services import pipeline_runs_service

router = APIRouter(
    prefix="/pipeline",
    tags=["Pipeline Control"],
)


class PipelineRunCreateRequest(BaseModel):
    operating_day_utc: Optional[date] = Field(
        default=None,
        description="Día operativo UTC en formato YYYY-MM-DD. Por defecto usa hoy UTC.",
    )
    dry_run: bool = Field(
        default=False,
        description="Si true, evita pasos con side effects.",
    )
    force: bool = Field(
        default=False,
        description=(
            "Si true, ignora reutilización de runs pending/running para el mismo "
            "operating_day_utc + dry_run."
        ),
    )


class PipelineRunResponse(BaseModel):
    id: int
    operating_day_utc: str
    status: Literal["pending", "running", "success", "warning", "failed"]
    trigger_source: str
    requested_by: Optional[str] = None
    dry_run: bool
    created_at_utc: str
    started_at_utc: Optional[str] = None
    finished_at_utc: Optional[str] = None
    updated_at_utc: str
    error_message: Optional[str] = None
    summary: Dict[str, Any] = Field(default_factory=dict)
    logs: List[Dict[str, Any]] = Field(default_factory=list)
    reused: bool = False


class PipelineRunsListResponse(BaseModel):
    count: int
    items: List[PipelineRunResponse]


def _utc_today() -> date:
    return datetime.now(timezone.utc).date()


@router.post("/runs", response_model=PipelineRunResponse, dependencies=[Depends(require_admin)])
def create_pipeline_run(
    payload: PipelineRunCreateRequest,
    admin_user: models.Usuario = Depends(require_admin),
) -> PipelineRunResponse:
    today_utc = _utc_today()
    operating_day = payload.operating_day_utc or today_utc

    if operating_day > today_utc:
        raise HTTPException(
            status_code=422,
            detail=(
                "operating_day_utc no puede estar en el futuro "
                f"(hoy UTC es {today_utc.isoformat()})."
            ),
        )

    run = pipeline_runs_service.enqueue_pipeline_run(
        operating_day_utc=operating_day.isoformat(),
        dry_run=bool(payload.dry_run),
        requested_by=getattr(admin_user, "email", None),
        trigger_source=pipeline_runs_service.RUN_SOURCE_MANUAL,
        force=bool(payload.force),
    )
    return PipelineRunResponse.model_validate(run)


@router.get("/runs", response_model=PipelineRunsListResponse, dependencies=[Depends(require_admin)])
def list_pipeline_runs(
    limit: int = Query(default=20, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> PipelineRunsListResponse:
    runs = pipeline_runs_service.list_pipeline_runs(limit=limit, offset=offset)
    return PipelineRunsListResponse(
        count=len(runs),
        items=[PipelineRunResponse.model_validate(item) for item in runs],
    )


@router.get("/runs/{run_id}", response_model=PipelineRunResponse, dependencies=[Depends(require_admin)])
def get_pipeline_run(run_id: int) -> PipelineRunResponse:
    run = pipeline_runs_service.get_pipeline_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Pipeline run not found.")
    return PipelineRunResponse.model_validate(run)


@router.get("/observability", dependencies=[Depends(require_admin)])
def pipeline_observability(
    stale_after_minutes: int = Query(default=180, ge=1, le=10080),
) -> Dict[str, Any]:
    return pipeline_runs_service.collect_pipeline_observability(
        stale_after_minutes=int(stale_after_minutes),
    )


@router.get("/scheduler", dependencies=[Depends(require_admin)])
def pipeline_scheduler_status() -> Dict[str, Any]:
    return {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        **pipeline_runs_service.scheduler_status(),
    }


@router.post("/scheduler/start", dependencies=[Depends(require_admin)])
def pipeline_scheduler_start() -> Dict[str, Any]:
    pipeline_runs_service.start_pipeline_scheduler()
    return {
        "started": True,
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        **pipeline_runs_service.scheduler_status(),
    }


@router.post("/scheduler/stop", dependencies=[Depends(require_admin)])
def pipeline_scheduler_stop() -> Dict[str, Any]:
    pipeline_runs_service.stop_pipeline_scheduler()
    return {
        "stopped": True,
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        **pipeline_runs_service.scheduler_status(),
    }
