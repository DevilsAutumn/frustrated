from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest_asyncio
from quater import TestClient

from frustratedai.app import app
from frustratedai.db.session import DatabaseSessionManager


@pytest_asyncio.fixture
async def client(tmp_path: Path) -> AsyncIterator[TestClient]:
    """A started TestClient backed by a fresh per-test SQLite database.

    The module-level ``app`` is shared, so each test points ``app.state.db`` at
    its own temp database and disposes it afterward — the same override-and-clean
    pattern FastAPI uses with ``app.dependency_overrides``. ``host="localhost"``
    keeps requests inside the app's default ``allowed_hosts``.
    """

    app.state.db = DatabaseSessionManager.create(
        f"sqlite+aiosqlite:///{tmp_path / 'frustratedai.sqlite3'}"
    )
    await app.state.db.create_tables()

    test_client = TestClient(app, host="localhost")
    await test_client.startup()
    try:
        yield test_client
    finally:
        await test_client.shutdown()
        await app.state.db.dispose()
