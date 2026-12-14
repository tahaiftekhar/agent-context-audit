"""Database engine and sessions.

An engine is a pool of connections. A session is one unit of work on one
connection: you add or change objects, then `commit()` writes them.
"""

from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import URL, Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import get_settings


def make_engine(url: str | URL) -> Engine:
    if str(url).startswith("sqlite"):
        # SQLite is only used by the tests. StaticPool keeps the single
        # in-memory database alive and shared between threads.
        engine = create_engine(url, connect_args={"check_same_thread": False}, poolclass=StaticPool)

        @event.listens_for(engine, "connect")
        def _enable_foreign_keys(connection, _record):  # SQLite ignores them by default
            connection.execute("PRAGMA foreign_keys=ON")

        return engine
    # pool_pre_ping checks a connection is alive before using it, so a database
    # restart does not surface as a failed request.
    return create_engine(url, pool_pre_ping=True)


@lru_cache
def get_engine() -> Engine:
    return make_engine(get_settings().resolved_database_url())


@lru_cache
def get_session_factory() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), expire_on_commit=False)


def get_session() -> Iterator[Session]:
    """FastAPI dependency: one session per request, always closed afterwards."""
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()
