"""
Framebloom — Celery application factory + task definitions.

Phase 2: run_video_graph now drives the full planner → specialist → composer graph.
"""
from __future__ import annotations

import json
import os
import sys

# Ensure project root is importable when Celery worker starts
sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))

import structlog
from celery import Celery
from dotenv import load_dotenv

load_dotenv()

log: structlog.BoundLogger = structlog.get_logger(__name__)

# ---------------------------------------------------------------------------
# Celery app
# ---------------------------------------------------------------------------

REDIS_URL: str = os.getenv("REDIS_URL", "redis://localhost:6379/0")

celery_app = Celery(
    "framebloom",
    broker=REDIS_URL,
    backend=REDIS_URL,
    include=["celery_tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    worker_prefetch_multiplier=1,
    task_acks_late=True,
    task_track_started=True,
    result_expires=3600,
    broker_connection_retry_on_startup=True,
)


# ---------------------------------------------------------------------------
# Tasks
# ---------------------------------------------------------------------------


@celery_app.task(bind=True, name="tasks.run_video_graph", max_retries=2)
def run_video_graph(self, project_id: str) -> dict:  # type: ignore[return]
    """
    Full LangGraph pipeline for a project:
      planner_node → router_node → specialist_node(s) → composer_node
    """
    from app.database import engine
    from app.models.project import Project
    from orchestration.planner import compiled_graph
    from sqlmodel import Session

    log.info("run_video_graph started", project_id=project_id)

    # Phase 1: mark project as planning, grab prompt
    with Session(engine) as session:
        project = session.get(Project, int(project_id))
        if not project:
            log.error("Project not found", project_id=project_id)
            return {"error": "project not found"}

        project.status = "planning"
        session.add(project)
        session.commit()
        user_prompt: str = project.prompt

    # Phase 2: build initial state
    with Session(engine) as session:
        project = session.get(Project, int(project_id))
        plan_dict = json.loads(project.json_plan) if project and project.json_plan else {}
        results_dict = json.loads(project.results) if project and project.results else {}

    initial_state = {
        "project_id": project_id,
        "user_prompt": user_prompt,
        "plan": plan_dict,
        "chosen_renderers": plan_dict.get("override_renderers", []),
        "scenes": [],
        "narration_text": "",
        "current_renderer": "",
        "status": "planning",
        "results": {},
        "errors": [],
        "final_mp4": None,
        "messages": [],
    }

    # Phase 3: invoke graph (blocks until composer_node finishes)
    try:
        final_state = compiled_graph.invoke(initial_state)
    except Exception as exc:
        log.error("Graph failed", project_id=project_id, error=str(exc))
        with Session(engine) as session:
            project = session.get(Project, int(project_id))
            if project:
                project.status = "error"
                project.error_message = str(exc)[:2000]
                session.add(project)
                session.commit()
        raise self.retry(exc=exc, countdown=10)

    # Phase 4: final DB sync (composer_node already updated most fields)
    with Session(engine) as session:
        project = session.get(Project, int(project_id))
        if project:
            # Ensure json_plan is persisted (might have been set by composer)
            if not project.json_plan and final_state.get("plan"):
                project.json_plan = json.dumps(final_state["plan"])
                session.add(project)
                session.commit()

    log.info(
        "run_video_graph complete",
        project_id=project_id,
        status=final_state.get("status"),
        results=final_state.get("results"),
    )
    return {
        "project_id": project_id,
        "status": final_state.get("status"),
        "results": final_state.get("results", {}),
        "errors": final_state.get("errors", []),
    }
