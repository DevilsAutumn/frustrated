from __future__ import annotations

import asyncio
import re
from datetime import timedelta

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from frustratedai.core.security import hash_password, hash_token, make_token, verify_password
from frustratedai.core.text import clean_text
from frustratedai.db.models import User, utc_now
from frustratedai.repositories.users import UserRepository
from frustratedai.schemas import UserSession
from frustratedai.services.mappers import user_session

SESSION_TTL = timedelta(days=30)
DISPLAY_NAME_MAX = 80
# Matches the users.email column (String(320)). Validating here turns an
# oversized address into a clean 400 instead of a Postgres length error at insert.
EMAIL_MAX = 320

# A pragmatic single-address check: one "@", non-empty local part, and a dotted
# domain. It rejects "@" and bare hostnames without trying to fully implement
# RFC 5322 (which no regex does well).
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

# Verifying against a real hash on the no-such-user path keeps login's timing
# the same whether or not the email exists, closing a user-enumeration oracle.
_DUMMY_PASSWORD_HASH = hash_password("timing-equalization-placeholder")


def normalize_email(email: str) -> str:
    return clean_text(email).strip().lower()


class AuthService:
    """Account and token operations over a single per-request session.

    The session's transaction is owned by the session resource: this service
    only reads and stages writes, and the request scope commits on success or
    rolls back on error.
    """

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.users = UserRepository(session)

    async def signup(
        self,
        *,
        email: str,
        password: str,
        display_name: str,
    ) -> tuple[UserSession, str]:
        email = normalize_email(email)
        display_name = clean_text(display_name).strip()
        if not _EMAIL_RE.match(email) or len(email) > EMAIL_MAX:
            raise ValueError("Enter a valid email address.")
        if len(password) < 8:
            raise ValueError("Password must be at least 8 characters.")
        if not display_name:
            raise ValueError("Display name is required.")
        if len(display_name) > DISPLAY_NAME_MAX:
            raise ValueError(f"Display name must be {DISPLAY_NAME_MAX} characters or fewer.")

        api_token = make_token("fai")
        # PBKDF2 is ~85ms of CPU; run it off the event loop so a burst of
        # signups/logins can't serialize every other in-flight request.
        password_hash = await asyncio.to_thread(hash_password, password)
        user = User(
            email=email,
            password_hash=password_hash,
            display_name=display_name,
            api_token_hash=hash_token(api_token),
        )

        try:
            await self.users.add(user)
        except IntegrityError as exc:
            raise ValueError("An account already exists for that email.") from exc

        _, session_token = await self.login(email=email, password=password)
        return user_session(user, api_token), session_token

    async def login(self, *, email: str, password: str) -> tuple[UserSession, str]:
        user = await self.users.get_by_email(normalize_email(email))
        if user is None:
            # Spend the same work as a real verify so absent and present accounts
            # are indistinguishable by response time (off the loop, as above).
            await asyncio.to_thread(verify_password, password, _DUMMY_PASSWORD_HASH)
            raise ValueError("Invalid email or password.")
        if not await asyncio.to_thread(verify_password, password, user.password_hash):
            raise ValueError("Invalid email or password.")

        token = make_token("session")
        await self.users.create_session(user.id, token, expires_at=utc_now() + SESSION_TTL)
        return user_session(user), token

    async def authenticate_session(self, token: str) -> UserSession | None:
        user = await self.users.get_by_session_token(token)
        return user_session(user) if user else None

    async def revoke_session(self, token: str) -> None:
        await self.users.delete_session(token)

    async def authenticate_api_token(self, token: str) -> UserSession | None:
        user = await self.users.get_by_api_token(token)
        return user_session(user) if user else None

    async def rotate_api_token(self, user_id: str) -> str:
        token = make_token("fai")
        user = await self.users.get_by_id(user_id)
        if user is None:
            raise LookupError("User not found.")
        user.api_token_hash = hash_token(token)
        return token
