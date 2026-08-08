"""SQLAlchemy engine and transactional session helpers."""

from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

from sqlalchemy import Engine, create_engine
from sqlalchemy.pool import StaticPool
from sqlalchemy.orm import Session, sessionmaker


def create_engine_from_url(url: str) -> Engine:
    """Create an engine for an application database URL.

    ``memory://`` is deliberately translated to a shared in-process SQLite
    database.  The old implementation rejected it, which made it impossible
    for tests and local workers to exercise the same repository/UoW path as a
    real database.  ``StaticPool`` keeps one SQLite connection alive so all
    sessions created by a UoW see the same in-memory schema.
    """
    if not url:
        raise ValueError("DATABASE_URL must be a SQLAlchemy database URL")
    if url == "memory://":
        return create_engine(
            "sqlite+pysqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
            future=True,
        )
    # The application ships psycopg3.  SQLAlchemy's bare ``postgresql://``
    # alias still defaults to the uninstalled psycopg2 dialect, so select the
    # installed driver explicitly while preserving caller URLs.
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://") :]
    return create_engine(url, pool_pre_ping=True, future=True)


def get_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Return a session factory with explicit transaction boundaries."""
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


@contextmanager
def session_scope(factory: sessionmaker[Session]) -> Iterator[Session]:
    """Yield a session and atomically commit or roll back its work."""
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
