"""SQLAlchemy engine + session scope for the bot-owned tables (feature 007).

One cached engine per database file, on the sync stdlib ``sqlite3`` driver.
``NullPool`` opens a fresh connection per checkout — mirroring the previous
per-call ``sqlite3.connect`` — so no connection is ever reused across FastAPI's
threadpool threads and nothing is held open. ``session_scope`` mirrors
``with sqlite3.connect(...) as conn``: commit on clean exit, rollback on error.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from functools import cache
from pathlib import Path

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

__all__ = ["engine_for", "session_scope"]


@cache
def _cached_engine(resolved_path: str) -> Engine:
    return create_engine(f"sqlite:///{resolved_path}", poolclass=NullPool)


def engine_for(db_path: str | Path) -> Engine:
    """The cached engine for one sqlite file (same file -> same engine)."""
    return _cached_engine(str(Path(db_path).resolve()))


@contextmanager
def session_scope(db_path: str | Path) -> Iterator[Session]:
    """One transaction per scope: commit on clean exit, rollback on error."""
    session = Session(engine_for(db_path))
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
