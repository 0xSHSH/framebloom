"""
Framebloom — /projects router (Phase 2).

Phase 2 additions:
  - POST /projects accepts optional `renderers` list
  - GET /projects/{id} includes RenderJob details
  - GET /render-outputs/{job_id} serves the MP4 file for download
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import AsyncIterator, Optional

import structlog
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel
from sqlmodel import Session, select
from sse_starlette.sse import EventSourceResponse

from app.database import get_session
from app.models.project import Project, RenderJob

log: structlog.BoundLogger = structlog.get_logger(__name__)

router = APIRouter(prefix="", tags=["projects"])
templates = Jinja2Templates(directory="app/templates")

# ---------------------------------------------------------------------------
# Request / Response schemas
# ---------------------------------------------------------------------------


class CreateProjectRequest(BaseModel):
    prompt: str
    renderers: Optional[list[str]] = None  # None = let the planner decide


class RenderJobResponse(BaseModel):
    job_id: int
    renderer: str
    status: str
    output_path: Optional[str] = None
    logs: Optional[str] = None


class ProjectResponse(BaseModel):
    project_id: int
    status: str
    prompt: str
    plan: Optional[dict] = None
    results: Optional[dict] = None
    error_message: Optional[str] = None
    created_at: str
    render_jobs: list[RenderJobResponse] = []


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _project_to_response(p: Project, session: Session) -> ProjectResponse:
    jobs = session.exec(
        select(RenderJob).where(RenderJob.project_id == p.id)
    ).all()
    return ProjectResponse(
        project_id=p.id,  # type: ignore[arg-type]
        status=p.status,
        prompt=p.prompt,
        plan=json.loads(p.json_plan) if p.json_plan else None,
        results=json.loads(p.results) if p.results else None,
        error_message=p.error_message,
        created_at=p.created_at.isoformat(),
        render_jobs=[
            RenderJobResponse(
                job_id=j.id,  # type: ignore[arg-type]
                renderer=j.renderer,
                status=j.status,
                output_path=j.output_path,
                logs=(j.logs or "")[-2000:] if j.logs else None,
            )
            for j in jobs
        ],
    )


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@router.get("/", response_class=HTMLResponse, tags=["ui"])
async def index(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(request=request, name="index.html", context={})


@router.post("/projects", response_model=ProjectResponse, status_code=201)
async def create_project(
    body: CreateProjectRequest,
    session: Session = Depends(get_session),
) -> ProjectResponse:
    if not body.prompt.strip():
        raise HTTPException(status_code=422, detail="prompt must not be empty")

    project = Project(prompt=body.prompt.strip(), status="pending")

    # Store override renderers as initial plan hint (planner can ignore)
    if body.renderers:
        project.json_plan = json.dumps({"override_renderers": body.renderers})

    session.add(project)
    session.commit()
    session.refresh(project)

    log.info("Project created", project_id=project.id, prompt=body.prompt[:80])

    from celery_tasks import run_video_graph  # noqa: PLC0415

    run_video_graph.delay(str(project.id))

    return _project_to_response(project, session)


@router.get("/projects", response_model=list[ProjectResponse])
async def list_projects(
    session: Session = Depends(get_session),
) -> list[ProjectResponse]:
    projects = session.exec(
        select(Project).order_by(Project.created_at.desc()).limit(50)  # type: ignore[arg-type]
    ).all()
    return [_project_to_response(p, session) for p in projects]


@router.get("/projects/{project_id}", response_model=ProjectResponse)
async def get_project(
    project_id: int,
    session: Session = Depends(get_session),
) -> ProjectResponse:
    project = session.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail=f"Project {project_id} not found")
    return _project_to_response(project, session)


@router.get("/render-outputs/{job_id}")
async def download_render(job_id: int, session: Session = Depends(get_session)) -> FileResponse:
    """Serve the rendered MP4 file for a given job ID."""
    job = session.get(RenderJob, job_id)
    if not job or not job.output_path:
        raise HTTPException(status_code=404, detail="Output not found")
    p = Path(job.output_path)
    if not p.exists():
        raise HTTPException(status_code=404, detail=f"File {p} not on disk")
    return FileResponse(path=str(p), media_type="video/mp4", filename=p.name)


@router.get("/projects/{project_id}/final-output")
async def download_final_output(project_id: int, session: Session = Depends(get_session)) -> FileResponse:
    """Serve the final stitched project MP4 (all scenes + scene audio)."""
    project = session.get(Project, project_id)
    if not project or not project.results:
        raise HTTPException(status_code=404, detail="Project output not found")

    try:
        results = json.loads(project.results)
        final_mp4 = results.get("final_mp4")
    except Exception:
        final_mp4 = None

    if not final_mp4:
        raise HTTPException(status_code=404, detail="Final output not available yet")

    p = Path(final_mp4)
    if not p.exists():
        raise HTTPException(status_code=404, detail=f"File {p} not on disk")
    return FileResponse(path=str(p), media_type="video/mp4", filename=p.name)


# ---------------------------------------------------------------------------
# SSE progress stream
# ---------------------------------------------------------------------------


@router.get("/progress/{project_id}")
async def project_progress(
    project_id: int,
    session: Session = Depends(get_session),
) -> EventSourceResponse:
    """Server-Sent Events stream — polls DB every 2 s, emits JSON status events."""

    async def event_generator() -> AsyncIterator[dict]:
        import asyncio

        last_status: str | None = None
        ticks = 0
        max_ticks = 300  # ~10 min

        while ticks < max_ticks:
            with Session(session.bind) as db:  # type: ignore[arg-type]
                project = db.get(Project, project_id)
                jobs = (
                    db.exec(select(RenderJob).where(RenderJob.project_id == project_id)).all()
                    if project else []
                )

            if not project:
                yield {"event": "error", "data": json.dumps({"error": "Project not found"})}
                return

            if project.status != last_status or ticks % 10 == 0:
                last_status = project.status
                payload: dict = {
                    "project_id": project_id,
                    "status": project.status,
                    "render_jobs": [
                        {
                            "job_id": j.id,
                            "renderer": j.renderer,
                            "status": j.status,
                            "output_path": j.output_path,
                        }
                        for j in jobs
                    ],
                }
                if project.json_plan and project.status in ("planned", "rendering", "done", "done_with_errors"):
                    try:
                        payload["plan"] = json.loads(project.json_plan)
                    except Exception:
                        pass
                if project.results and project.status in ("done", "done_with_errors"):
                    try:
                        payload["results"] = json.loads(project.results)
                    except Exception:
                        pass

                yield {"event": "status", "data": json.dumps(payload)}

            if project.status in ("done", "done_with_errors", "error"):
                yield {"event": "close", "data": json.dumps({"final_status": project.status})}
                return

            await asyncio.sleep(2)
            ticks += 1

        yield {"event": "timeout", "data": json.dumps({"message": "SSE stream timed out"})}

    return EventSourceResponse(event_generator())
