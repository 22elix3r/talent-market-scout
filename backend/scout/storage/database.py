"""Async SQLAlchemy engine, psycopg3 pool for LangGraph checkpointer/store, and advisory locks."""

from __future__ import annotations

import hashlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.store.postgres.aio import AsyncPostgresStore
from psycopg_pool import AsyncConnectionPool
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from scout.settings import Settings, get_settings


def advisory_lock_key(thread_id: str) -> int:
    """Derive a deterministic signed 64-bit PostgreSQL advisory lock key for a graph thread."""
    digest = hashlib.blake2b(thread_id.encode("utf-8"), digest_size=8).digest()
    raw = int.from_bytes(digest, byteorder="big", signed=False)
    # Map into signed int64 range
    return raw - (1 << 63) if raw >= (1 << 63) else raw


class DatabaseManager:
    """Manages SQLAlchemy async engine + psycopg3 pool for LangGraph Saver & Store."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.engine: AsyncEngine = create_async_engine(
            self.settings.scout_database_url,
            pool_pre_ping=True,
            pool_size=10,
            max_overflow=15,
            echo=False,
        )
        self.session_factory: async_sessionmaker[AsyncSession] = async_sessionmaker(
            bind=self.engine,
            expire_on_commit=False,
            autoflush=False,
        )
        self._lg_pool: AsyncConnectionPool[Any] | None = None
        self._checkpointer: AsyncPostgresSaver | None = None
        self._store: AsyncPostgresStore | None = None

    async def start_langgraph_backends(self) -> None:
        """Open psycopg3 connection pool and initialize LangGraph checkpoint & store schemas."""
        if self._lg_pool is not None:
            return
        self._lg_pool = AsyncConnectionPool(
            conninfo=self.settings.psycopg_dsn,
            min_size=2,
            max_size=12,
            open=False,
            kwargs={"autocommit": True, "prepare_threshold": 0},
        )
        await self._lg_pool.open()
        self._checkpointer = AsyncPostgresSaver(self._lg_pool)
        await self._checkpointer.setup()
        self._store = AsyncPostgresStore(self._lg_pool)
        await self._store.setup()

    @property
    def checkpointer(self) -> AsyncPostgresSaver:
        if self._checkpointer is None:
            raise RuntimeError(
                "LangGraph checkpointer not initialized; call start_langgraph_backends()."
            )
        return self._checkpointer

    @property
    def store(self) -> AsyncPostgresStore:
        if self._store is None:
            raise RuntimeError("LangGraph store not initialized; call start_langgraph_backends().")
        return self._store

    @property
    def pool(self) -> AsyncConnectionPool[Any]:
        if self._lg_pool is None:
            raise RuntimeError("psycopg pool not initialized; call start_langgraph_backends().")
        return self._lg_pool

    @asynccontextmanager
    async def session(self) -> AsyncIterator[AsyncSession]:
        """Provide an async SQLAlchemy session."""
        async with self.session_factory() as sess:
            yield sess

    @asynccontextmanager
    async def thread_advisory_lock(self, thread_id: str) -> AsyncIterator[bool]:
        """Hold a PostgreSQL session advisory lock on a dedicated connection for one thread."""
        key = advisory_lock_key(thread_id)
        async with self.pool.connection() as conn:
            cur = await conn.execute("SELECT pg_try_advisory_lock(%s)", (key,))
            row = await cur.fetchone()
            acquired = bool(row and row[0])
            try:
                yield acquired
            finally:
                if acquired:
                    await conn.execute("SELECT pg_advisory_unlock(%s)", (key,))

    async def check_ready(self) -> tuple[bool, str]:
        """Verify DB connectivity and return current Alembic migration version."""
        try:
            async with self.engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
                res = await conn.execute(
                    text(
                        "SELECT version_num FROM alembic_version LIMIT 1"
                    )
                )
                row = res.first()
                version = str(row[0]) if row else "unmigrated"
                return True, version
        except Exception as exc:
            return False, f"error: {type(exc).__name__}"

    async def close(self) -> None:
        """Close psycopg3 pool and SQLAlchemy engine cleanly."""
        if self._lg_pool is not None:
            await self._lg_pool.close()
            self._lg_pool = None
            self._checkpointer = None
            self._store = None
        await self.engine.dispose()


_DB_MANAGER: DatabaseManager | None = None


def get_db_manager(settings: Settings | None = None) -> DatabaseManager:
    """Return singleton DatabaseManager for current process."""
    global _DB_MANAGER
    if _DB_MANAGER is None:
        _DB_MANAGER = DatabaseManager(settings=settings)
    return _DB_MANAGER


def reset_db_manager() -> None:
    """Reset singleton DatabaseManager (used in tests)."""
    global _DB_MANAGER
    _DB_MANAGER = None
