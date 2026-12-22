"""
Framebloom — Core ORM models.

Three tables:
  Project          — one record per user-submitted prompt
  RenderJob        — one per (project × renderer) combination
  RenderIteration  — one per auto-fix attempt inside a RenderJob
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from sqlmodel import Field, SQLModel


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Project(SQLModel, table=True):
    """Top-level video project created from a user prompt."""

    id: Optional[int] = Field(default=None, primary_key=True)
    prompt: str = Field(index=True)
    status: str = Field(default="pending")  # pending | planning | rendering | done | error

    # JSON strings (avoids extra joins for Phase 1; Phase 5 can normalise)
    json_plan: Optional[str] = Field(default=None)         # serialised plan dict
    results: Optional[str] = Field(default=None)           # serialised {renderer: path} dict
    error_message: Optional[str] = Field(default=None)

    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class RenderJob(SQLModel, table=True):
    """One render attempt per (project, renderer) pair."""

    id: Optional[int] = Field(default=None, primary_key=True)
    project_id: int = Field(foreign_key="project.id", index=True)
    renderer: str = Field(index=True)  # moviepy | manim | opencv | ...
    status: str = Field(default="queued")  # queued | running | done | error

    code: Optional[str] = Field(default=None)         # generated renderer code
    output_path: Optional[str] = Field(default=None)  # path to .mp4 / .gif
    logs: Optional[str] = Field(default=None)         # captured stdout/stderr

    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class RenderIteration(SQLModel, table=True):
    """One auto-fix cycle within a RenderJob (up to 5 per job)."""

    id: Optional[int] = Field(default=None, primary_key=True)
    job_id: int = Field(foreign_key="renderjob.id", index=True)
    iteration: int = Field(default=1)  # 1-based counter

    code: str                             # the generated code for this attempt
    logs: str = Field(default="")         # execution output
    error: Optional[str] = Field(default=None)  # error text, or None on success

    created_at: datetime = Field(default_factory=utc_now)
