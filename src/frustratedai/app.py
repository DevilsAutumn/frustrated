from __future__ import annotations

from quater import CORSConfig, Quater

from frustratedai.api.auth import build_auth
from frustratedai.api.routes import api, root
from frustratedai.core.config import settings
from frustratedai.db.session import DatabaseSessionManager

app = Quater(
    name="frustratedai",
    debug=settings.debug,
    allowed_hosts=settings.allowed_hosts,
    cors=CORSConfig(
        allowed_origins=settings.cors_allowed_origins,
        allowed_headers=("Authorization", "Content-Type"),
        allow_credentials=False,
    ),
    auth=build_auth(),
    docs_path="/api/docs",
    openapi_path="/api/openapi.json",
)
# create_async_engine is lazy — no connection opens at import, so module-level
# construction is safe. Tests swap this for a per-test database (see conftest).
app.state.db = DatabaseSessionManager.create(settings.database_url)


@app.on_startup
async def _startup() -> None:
    if settings.auto_create_tables:
        await app.state.db.create_tables()


@app.on_shutdown
async def _shutdown() -> None:
    await app.state.db.dispose()


app.include(root)
app.include(api)
