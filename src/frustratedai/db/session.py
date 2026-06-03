"""Database engine, session factory, and the per-request session resource.

The session is a ``scope="function"`` Quater :class:`~quater.Resource`: it opens
one :class:`AsyncSession` per request, hands it to the authenticator and the
handler through the *same* scope, and tears down **before the response is sent**
so that a commit failure becomes a real error response instead of a silent
success. It commits when the handler succeeds and rolls back on any error.
Because auth and the handler share the scope, a request opens exactly one
session no matter how many things ask for it.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Annotated

from quater import Request, Resource
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from frustratedai.db.models import Base


@dataclass(frozen=True)
class DatabaseSessionManager:
    engine: AsyncEngine
    sessionmaker: async_sessionmaker[AsyncSession]

    @classmethod
    def create(cls, database_url: str) -> DatabaseSessionManager:
        engine = create_async_engine(database_url, pool_pre_ping=True)
        return cls(
            engine=engine,
            sessionmaker=async_sessionmaker(engine, expire_on_commit=False),
        )

    async def create_tables(self) -> None:
        async with self.engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

    async def dispose(self) -> None:
        await self.engine.dispose()


async def provide_session(request: Request) -> AsyncIterator[AsyncSession]:
    app = request.app
    assert app is not None, "session resource requires an app-bound request"
    manager: DatabaseSessionManager = app.state.db
    async with manager.sessionmaker() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


session_resource = Resource(provide_session, name="db_session", scope="function")
SessionDep = Annotated[AsyncSession, session_resource]
