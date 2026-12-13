"""Test fixtures.

The grouping tests run against a real PostgreSQL, because the models use JSONB
and a native enum and I would rather test the query I actually ship than a
SQLite-shaped imitation of it. CI starts Postgres as a service; locally
`docker compose up -d db` does it. If no database answers, these tests skip
with a message instead of failing, so a clone without Docker still runs the
pure unit tests.
"""

from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from incidentscribe.config import settings
from incidentscribe.db.models import Base


@pytest_asyncio.fixture
async def db_session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine(settings.database_url)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
            await conn.run_sync(Base.metadata.create_all)
    except Exception as exc:  # pragma: no cover - environment dependent
        await engine.dispose()
        pytest.skip(f"no PostgreSQL at {settings.database_url!r}: {exc}")

    maker = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    async with maker() as session:
        yield session

    await engine.dispose()
