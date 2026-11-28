"""PostgreSQL engine and session management."""

import os
from functools import lru_cache
from typing import Generator

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker


def get_database_url():
    """Read and normalize the database URL without exposing credentials."""
    raw_url = os.getenv("DATABASE_URL")

    if not raw_url:
        raise RuntimeError("DATABASE_URL is not configured.")

    url = make_url(raw_url)

    if url.drivername in ("postgresql", "postgres"):
        url = url.set(drivername="postgresql+psycopg")

    return url


@lru_cache(maxsize=1)
def get_engine():
    """Create one reusable SQLAlchemy engine."""
    return create_engine(
        get_database_url(),
        pool_pre_ping=True,
        future=True,
    )


@lru_cache(maxsize=1)
def get_session_factory():
    """Create the database session factory."""
    return sessionmaker(
        bind=get_engine(),
        class_=Session,
        autoflush=False,
        expire_on_commit=False,
    )


def get_db() -> Generator[Session, None, None]:
    """Provide a database session and always close it."""
    session = get_session_factory()()

    try:
        yield session
    finally:
        session.close()


def check_database_connection() -> bool:
    """Check PostgreSQL connectivity with a lightweight query."""
    with get_engine().connect() as connection:
        connection.execute(text("SELECT 1"))

    return True
