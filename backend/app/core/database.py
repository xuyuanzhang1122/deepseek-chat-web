from collections.abc import AsyncGenerator

from sqlalchemy import JSON
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from app.core.config import settings

# Cross-dialect JSONB type: uses native JSONB on PostgreSQL and JSON on SQLite/others.
JSONBType = JSON().with_variant(JSONB(), "postgresql")


class Base(DeclarativeBase):
    pass


def create_engine_from_url(database_url: str) -> AsyncEngine:
    connect_args: dict = {}
    engine_kwargs: dict = {"pool_pre_ping": True}
    if database_url.startswith("sqlite"):
        connect_args["check_same_thread"] = False
        engine_kwargs.pop("pool_pre_ping", None)
    return create_async_engine(database_url, connect_args=connect_args, **engine_kwargs)


engine: AsyncEngine = create_engine_from_url(settings.DATABASE_URL)

async_session_factory: async_sessionmaker[AsyncSession] = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


def set_session_factory(factory: async_sessionmaker[AsyncSession]) -> None:
    """Allow tests to override the global async_session_factory used by background tasks."""
    global async_session_factory
    async_session_factory = factory


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with async_session_factory() as session:
        yield session
