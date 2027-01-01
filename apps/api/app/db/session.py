"""Synchronous SQLAlchemy engine and request-scoped sessions."""

from collections.abc import Generator
from typing import Any

from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings

settings = get_settings()

#: Seconds a SQLite write waits for the file before giving up. PostgreSQL needs nothing here.
SQLITE_BUSY_TIMEOUT = 30
_SQLITE = settings.DATABASE_URL.startswith("sqlite")

#: An in-memory SQLite database *is* its single connection — open a second one and you are looking
#: at a different, empty database — so SQLAlchemy keeps one per thread and refuses pool sizing for
#: it. That is the test and notebook database; everything else (PostgreSQL, and the SQLite file the
#: end-to-end and load runs use) gets a real pool and the sizing below.
_SINGLE_CONNECTION = _SQLITE and (":memory:" in settings.DATABASE_URL or "mode=memory" in settings.DATABASE_URL)

#: Sized against the number of threads that may serve requests at once, which `app.main` sets to
#: match: a synchronous handler holds its connection for the whole request, so the pool is the real
#: concurrency limit whether or not anybody configured it to be.
POOL_SIZING: dict[str, Any] = (
    {}
    if _SINGLE_CONNECTION
    else {
        "pool_size": settings.DATABASE_POOL_SIZE,
        "max_overflow": settings.DATABASE_MAX_OVERFLOW,
        "pool_timeout": settings.DATABASE_POOL_TIMEOUT_SECONDS,
    }
)

engine = create_engine(
    settings.DATABASE_URL,
    echo=settings.DATABASE_ECHO,
    pool_pre_ping=True,
    connect_args={"timeout": SQLITE_BUSY_TIMEOUT} if _SQLITE else {},
    **POOL_SIZING,
)


if _SQLITE:
    # Deployments run PostgreSQL; SQLite is the development and end-to-end database, and it has
    # one writer at a time. The API is threaded, so one page easily puts two writes in flight —
    # the language-model call log and the audit event every request writes were the pair that
    # first collided, and the call that found the file locked failed rather than waited.
    #
    # Write-ahead logging is what makes that work: without it a reader blocks the writer, and a
    # request session stays open for the whole request, so a single read was enough to fail
    # somebody else's write. With it, readers and one writer run at once and the busy timeout
    # above covers the rest.

    @event.listens_for(engine, "connect")
    def _sqlite_connection(dbapi_connection: Any, _record: Any) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.close()


SessionLocal = sessionmaker(bind=engine, class_=Session, autoflush=False, expire_on_commit=False)


def get_db() -> Generator[Session, None, None]:
    """Yield a session and always roll back unfinished work before closing it."""
    session = SessionLocal()
    try:
        yield session
    except Exception:
        session.rollback()
        raise
    finally:
        if session.in_transaction():
            session.rollback()
        session.close()
