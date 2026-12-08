"""Test configuration and fixtures.

Uses an in-memory SQLite database so tests never touch the production DB.
"""

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.database import Base
from app.dependencies.auth import require_api_key
from app.dependencies.db import get_db
from app.main import app

# ── In-memory DB — completely isolated from production ──
TEST_DATABASE_URL = "sqlite+aiosqlite://"

test_engine = create_async_engine(TEST_DATABASE_URL, echo=False)
TestSession = async_sessionmaker(test_engine, class_=AsyncSession, expire_on_commit=False)


# Enforce FK constraints in SQLite (off by default) so tests catch real FK violations.
from sqlalchemy import event  # noqa: E402


@event.listens_for(test_engine.sync_engine, "connect")
def _set_sqlite_pragma(dbapi_conn, _):
    cursor = dbapi_conn.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


async def override_get_db():
    async with TestSession() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def override_require_api_key():
    """Skip auth in tests — return a fake key."""
    return "test-key"


app.dependency_overrides[get_db] = override_get_db
app.dependency_overrides[require_api_key] = override_require_api_key


@pytest.fixture(autouse=True)
async def setup_db():
    """Create all tables before each test, drop after."""
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)


@pytest.fixture
async def client():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


@pytest.fixture
async def db_session():
    """Provide a test DB session for seeding data in test helpers."""
    async with TestSession() as session:
        yield session


@pytest.fixture
async def raw_client():
    """Client WITHOUT auth override — for testing auth enforcement."""
    # Temporarily remove the auth override
    original = app.dependency_overrides.pop(require_api_key, None)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            yield ac
    finally:
        # Restore the override
        if original is not None:
            app.dependency_overrides[require_api_key] = original
