"""
Framebloom — Database engine + session factory.

Single module so every other part of the app imports from one place.
"""
from __future__ import annotations

import os

from dotenv import load_dotenv
from sqlmodel import Session, SQLModel, create_engine

load_dotenv()

DATABASE_URL: str = os.getenv("DATABASE_URL", "sqlite:///./app.db")

# connect_args only needed for SQLite (allows multi-thread usage)
_connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}

engine = create_engine(DATABASE_URL, echo=False, connect_args=_connect_args)


def create_db_and_tables() -> None:
    """Create all SQLModel tables if they don't exist yet."""
    SQLModel.metadata.create_all(engine)


def get_session():
    """FastAPI dependency: yields a DB session, auto-closes on exit."""
    with Session(engine) as session:
        yield session
