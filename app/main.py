"""
Framebloom — FastAPI application entry point.

Phase 1: adds DB init, project router, Jinja2 templates.
"""
from __future__ import annotations

import os
from contextlib import asynccontextmanager
from typing import AsyncIterator

import structlog
import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

# Load environment variables from .env if it exists
load_dotenv()

# ---------------------------------------------------------------------------
# Structured logging setup
# ---------------------------------------------------------------------------
structlog.configure(
    processors=[
        structlog.stdlib.add_log_level,
        structlog.stdlib.PositionalArgumentsFormatter(),
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.StackInfoRenderer(),
        structlog.dev.ConsoleRenderer(),
    ],
    wrapper_class=structlog.BoundLogger,
    context_class=dict,
    logger_factory=structlog.PrintLoggerFactory(),
)

log: structlog.BoundLogger = structlog.get_logger(__name__)

# ---------------------------------------------------------------------------
# Application lifespan — startup / shutdown hooks
# ---------------------------------------------------------------------------


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Run startup tasks before yielding, shutdown tasks after."""
    log.info("Framebloom starting up", version="0.1.0")

    # Create DB tables (idempotent)
    from app.database import create_db_and_tables
    create_db_and_tables()
    log.info("Database tables initialised")

    yield

    log.info("Framebloom shutting down")


# ---------------------------------------------------------------------------
# FastAPI app
# ---------------------------------------------------------------------------

app = FastAPI(
    title="Framebloom",
    description=(
        "A web-first, text-to-video generation platform using pure Python "
        "LLM orchestration and pluggable deterministic renderers."
    ),
    version="0.1.0",
    lifespan=lifespan,
)


# ---------------------------------------------------------------------------
# Routers
# ---------------------------------------------------------------------------

from app.routers.projects import router as projects_router  # noqa: E402

app.include_router(projects_router)


# ---------------------------------------------------------------------------
# Built-in health routes (kept separate from project router)
# ---------------------------------------------------------------------------


@app.get("/health", tags=["health"])
async def health() -> JSONResponse:
    """Lightweight liveness probe used by Docker / orchestrators."""
    return JSONResponse(content={"status": "healthy"})


@app.get("/api/info", tags=["health"])
async def api_info() -> JSONResponse:
    """Return service metadata."""
    return JSONResponse(
        content={
            "service": "Framebloom",
            "version": "0.1.0",
            "status": "ok",
        }
    )


# ---------------------------------------------------------------------------
# Dev-server entry (used when running outside Docker)
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        port=int(os.getenv("PORT", "8000")),
        reload=True,
        log_level="info",
    )
