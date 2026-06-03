"""Request-scoped resources injected into handlers.

The services depend on the per-request session resource, so Quater resolves the
session once and builds each service on top of it — the framework's
"resources that depend on other resources". ``CurrentUser`` reads the object the
authenticator already loaded into ``AuthContext.payload``, so a protected
handler gets the signed-in user without a second query.
"""

from __future__ import annotations

from typing import Annotated, cast

from quater import Request, Resource

from frustratedai.db.session import SessionDep
from frustratedai.schemas import UserSession
from frustratedai.services.auth import AuthService
from frustratedai.services.frustrations import FrustrationService


def provide_auth_service(session: SessionDep) -> AuthService:
    return AuthService(session)


def provide_frustration_service(session: SessionDep) -> FrustrationService:
    return FrustrationService(session)


async def provide_current_user(request: Request) -> UserSession:
    assert request.auth is not None, "current user requires an authenticated surface"
    return cast(UserSession, request.auth.payload)


# The services hold the per-request session, so they are function-scoped too:
# a request-scoped resource may not depend on a function-scoped one. CurrentUser
# only reads AuthContext.payload (no session), so it stays request-scoped.
auth_service_resource = Resource(provide_auth_service, scope="function")
frustration_service_resource = Resource(provide_frustration_service, scope="function")
current_user_resource = Resource(provide_current_user)

AuthServiceDep = Annotated[AuthService, auth_service_resource]
FrustrationServiceDep = Annotated[FrustrationService, frustration_service_resource]
CurrentUser = Annotated[UserSession, current_user_resource]
