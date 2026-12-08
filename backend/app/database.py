"""Async SQLAlchemy engine and session factory."""

from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.config import settings

engine = create_async_engine(settings.database_url, echo=False)


# Enable WAL mode and busy_timeout for SQLite to allow concurrent access.
# Without WAL, background tasks (benchmarks) lock the entire DB and block API requests.
@event.listens_for(engine.sync_engine, "connect")
def _set_sqlite_pragma(dbapi_conn, connection_record):
    cursor = dbapi_conn.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")      # Enforce FK constraints
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA busy_timeout=30000")  # Wait up to 30s for lock
    cursor.execute("PRAGMA synchronous=NORMAL")  # Safe with WAL, better perf
    cursor.close()


async_session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


async def init_db() -> None:
    # Import all models so Base.metadata discovers their tables
    import app.middleware.provenance  # noqa: F401 (AuditLog)
    import app.models.benchmark  # noqa: F401
    import app.models.epoch  # noqa: F401
    import app.models.hypothesis_ledger  # noqa: F401
    import app.models.instance  # noqa: F401
    import app.models.knowledge  # noqa: F401
    import app.models.miner_version  # noqa: F401

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

