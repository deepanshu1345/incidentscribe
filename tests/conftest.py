"""Test fixtures.

The grouping and API tests run against a real PostgreSQL, because the models
use JSONB and a native enum and I would rather test the query I actually ship
than a SQLite-shaped imitation of it.

They run against their own database, never the application one. The fixture
drops and recreates every table, so pointing it at the app database would
delete the demo data -- which is exactly what happened once. The test database
is `<app database>_test`, created automatically if it does not exist, or
whatever `TEST_DATABASE_URL` names.

CI starts Postgres as a service; locally `docker compose up -d db` does it. If
no database answers, these tests skip with a message instead of failing, so a
clone without Docker still runs the pure unit tests.
"""

import os
from collections.abc import AsyncIterator
from urllib.parse import urlsplit, urlunsplit

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from incidentscribe.config import settings
from incidentscribe.db.models import Base


def _with_database(url: str, name: str) -> str:
    parts = urlsplit(url)
    return urlunsplit(parts._replace(path=f"/{name}"))


def database_url_for_tests() -> str:
    """Never the application database, whatever DATABASE_URL says."""
    if override := os.environ.get("TEST_DATABASE_URL"):
        return override

    app_url = settings.database_url
    name = urlsplit(app_url).path.lstrip("/") or "incidentscribe"
    return app_url if name.endswith("_test") else _with_database(app_url, f"{name}_test")


async def _ensure_database_exists(url: str) -> None:
    """CREATE DATABASE if needed, from the server's default database."""
    name = urlsplit(url).path.lstrip("/")
    admin_url = _with_database(url, "postgres")
    admin = create_async_engine(admin_url, isolation_level="AUTOCOMMIT")
    try:
        async with admin.connect() as conn:
            from sqlalchemy import text

            exists = await conn.scalar(
                text("select 1 from pg_database where datname = :name"), {"name": name}
            )
            if not exists:
                await conn.execute(text(f'create database "{name}"'))
    finally:
        await admin.dispose()


@pytest_asyncio.fixture
async def db_session() -> AsyncIterator[AsyncSession]:
    url = database_url_for_tests()
    try:
        await _ensure_database_exists(url)
    except Exception as exc:  # pragma: no cover - environment dependent
        pytest.skip(f"no PostgreSQL for tests at {url!r}: {exc}")

    engine = create_async_engine(url)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
            await conn.run_sync(Base.metadata.create_all)
    except Exception as exc:  # pragma: no cover - environment dependent
        await engine.dispose()
        pytest.skip(f"no PostgreSQL for tests at {url!r}: {exc}")

    maker = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    async with maker() as session:
        yield session

    await engine.dispose()
