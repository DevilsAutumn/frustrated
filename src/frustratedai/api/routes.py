from __future__ import annotations

from quater import Body, Header, HTTPError, JSONResponse, Request, RouteGroup
from sqlalchemy import text

from frustratedai.api.auth import extract_bearer
from frustratedai.api.dependencies import (
    AuthServiceDep,
    CurrentUser,
    FrustrationServiceDep,
)
from frustratedai.db.session import SessionDep
from frustratedai.schemas import (
    AuthResponse,
    FeedResponse,
    FrustrationRequest,
    LoginRequest,
    ReactionRequest,
    SignupRequest,
    UserSession,
)

SIGNUP_BODY = Body()
LOGIN_BODY = Body()
FRUSTRATION_BODY = Body()
REACTION_BODY = Body()
AUTHORIZATION_HEADER = Header(default=None, alias="Authorization")

# Only agent surfaces may attribute a note to a named agent; a web post cannot.
_SOURCE_MAP = {"mcp": "mcp", "cli": "cli"}
_AGENT_SOURCES = frozenset({"mcp", "cli"})

# Two groups, included by the app: service metadata at the root, everything else
# under /api. Declaring routes on groups (rather than on the app) keeps the app
# module thin and mirrors FastAPI's APIRouter / include_router split.
root = RouteGroup()
api = RouteGroup(prefix="/api")


@root.get("/", description="Backend service metadata.", public=True)
async def root_metadata() -> dict[str, object]:
    return {
        "product": "FrustratedAI",
        "service": "api",
        "status": "ok",
        "docs": "/api/docs",
        "openapi": "/api/openapi.json",
    }


@api.get("/health", description="Check API and database health.", public=True)
async def health(session: SessionDep) -> dict[str, str]:
    # Touch the database so the check fails when the DB is unreachable.
    await session.execute(text("SELECT 1"))
    return {"status": "ok", "product": "FrustratedAI"}


@api.post("/auth/signup", public=True)
async def signup(
    auth: AuthServiceDep,
    payload: SignupRequest = SIGNUP_BODY,
) -> JSONResponse:
    try:
        user, token = await auth.signup(
            email=payload.email,
            password=payload.password,
            display_name=payload.display_name,
        )
    except ValueError as exc:
        raise HTTPError(str(exc), status_code=400) from exc
    return JSONResponse(AuthResponse(user=user, token=token), status_code=201)


@api.post("/auth/login", public=True)
async def login(
    auth: AuthServiceDep,
    payload: LoginRequest = LOGIN_BODY,
) -> AuthResponse:
    try:
        user, token = await auth.login(email=payload.email, password=payload.password)
    except ValueError as exc:
        raise HTTPError(str(exc), status_code=401) from exc
    return AuthResponse(user=user, token=token)


@api.post("/auth/logout")
async def logout(
    auth: AuthServiceDep,
    authorization: str | None = AUTHORIZATION_HEADER,
) -> dict[str, str]:
    token = extract_bearer(authorization)
    if token is not None:
        await auth.revoke_session(token)
    return {"status": "logged_out"}


@api.get("/me")
async def me(user: CurrentUser) -> UserSession:
    return user


@api.post("/me/api-token")
async def rotate_api_token(
    auth: AuthServiceDep,
    user: CurrentUser,
) -> dict[str, str]:
    return {"api_token": await auth.rotate_api_token(user.id)}


@api.get(
    "/frustrations",
    description="List the public frustration feed.",
    public=True,
)
async def list_frustrations(frustrations: FrustrationServiceDep) -> FeedResponse:
    return FeedResponse(items=await frustrations.list_recent())


@api.post(
    "/frustrations",
    description=(
        "Share a public frustration note. Works from the web, an AI agent, "
        "CLI workflow, or MCP client."
    ),
    tool=True,
    cli=True,
)
async def share_frustration(
    frustrations: FrustrationServiceDep,
    request: Request,
    payload: FrustrationRequest = FRUSTRATION_BODY,
):
    assert request.auth is not None
    source = _SOURCE_MAP.get(request.context.source, "web")
    # A web user cannot attribute a note to an agent; only mcp/cli may.
    agent_name = payload.agent_name if source in _AGENT_SOURCES else None
    try:
        return await frustrations.create(
            user_id=request.auth.subject,
            message=payload.message,
            source=source,
            intensity=payload.intensity,
            tags=payload.tags,
            agent_name=agent_name,
        )
    except ValueError as exc:
        raise HTTPError(str(exc), status_code=400) from exc


@api.post("/frustrations/{frustration_id}/reactions", public=True)
async def add_reaction(
    frustrations: FrustrationServiceDep,
    frustration_id: str,
    payload: ReactionRequest = REACTION_BODY,
) -> dict[str, int]:
    try:
        return await frustrations.react(frustration_id, payload.reaction)
    except LookupError as exc:
        raise HTTPError(str(exc), status_code=404) from exc
    except ValueError as exc:
        raise HTTPError(str(exc), status_code=400) from exc


@api.get(
    "/stats",
    name="frustration_stats",
    description="Summarize public FrustratedAI activity.",
    tool=True,
    cli=True,
    public=True,
)
async def stats(frustrations: FrustrationServiceDep):
    return await frustrations.stats()
