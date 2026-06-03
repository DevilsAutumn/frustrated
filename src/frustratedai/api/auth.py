"""Per-surface authentication.

Quater runs exactly one authenticator per request, chosen by the call source.
The HTTP API trusts session tokens minted at login; the agent surfaces (MCP and
CLI) trust the long-lived agent token. Both do the cheap header check first,
then resolve the request's :class:`AuthService` — sharing the same session the
handler will use — and stash the loaded user in ``AuthContext.payload`` so the
handler can read it back without re-querying.
"""

from __future__ import annotations

from quater import AuthConfig, AuthContext, HTTPError, Request

from frustratedai.api.dependencies import auth_service_resource
from frustratedai.schemas import UserSession


def extract_bearer(value: str | None) -> str | None:
    if not value:
        return None
    if value.lower().startswith("bearer "):
        return value[7:].strip()
    return value.strip()


def _context(user: UserSession, request: Request) -> AuthContext:
    return AuthContext(
        subject=user.id,
        payload=user,
        metadata={
            "email": user.email,
            "display_name": user.display_name,
            "path": request.path,
        },
    )


async def authenticate_api(request: Request) -> AuthContext:
    """HTTP API surface: a browser session token from login."""

    token = extract_bearer(request.headers.get("authorization"))
    if not token:
        raise HTTPError("Authentication required.", status_code=401)
    auth = await request.resolve(auth_service_resource)
    user = await auth.authenticate_session(token)
    if user is None:
        raise HTTPError("Authentication required.", status_code=401)
    return _context(user, request)


async def authenticate_agent(request: Request) -> AuthContext:
    """MCP and CLI surfaces: the long-lived agent token."""

    token = extract_bearer(request.headers.get("authorization"))
    if not token:
        raise HTTPError("MCP and CLI access requires a bearer token.", status_code=401)
    auth = await request.resolve(auth_service_resource)
    user = await auth.authenticate_api_token(token)
    if user is None:
        raise HTTPError("MCP and CLI access requires a valid bearer token.", status_code=401)
    return _context(user, request)


def build_auth() -> list[AuthConfig]:
    return [
        AuthConfig(authenticate_api, surfaces=["api"], name="session"),
        AuthConfig(authenticate_agent, surfaces=["mcp", "cli"], name="agent-token"),
    ]
