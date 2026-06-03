from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from frustratedai.core.text import clean_text
from frustratedai.db.models import FrustrationEntry
from frustratedai.repositories.frustrations import FrustrationRepository
from frustratedai.repositories.users import UserRepository
from frustratedai.schemas import Frustration, StatsResponse
from frustratedai.services.mappers import frustration_dto

VALID_REACTIONS = {"same", "ouch", "fixed", "curious"}


def normalize_tags(tags: list[str]) -> list[str]:
    clean: list[str] = []
    for tag in tags:
        value = clean_text(tag).strip().lower().replace(" ", "-")
        if value and value not in clean:
            clean.append(value[:32])
    return clean[:6]


class FrustrationService:
    """Frustration feed operations over a single per-request session."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.frustrations = FrustrationRepository(session)
        self.users = UserRepository(session)

    async def create(
        self,
        *,
        user_id: str,
        message: str,
        source: str,
        intensity: int,
        tags: list[str],
        agent_name: str | None,
    ) -> Frustration:
        message = clean_text(message, allow_newlines=True).strip()
        source = source.strip().lower()[:32] or "web"
        intensity = max(1, min(10, int(intensity)))
        if len(message) < 8:
            raise ValueError("Frustration message must be at least 8 characters.")
        if len(message) > 560:
            raise ValueError("Frustration message must stay under 560 characters.")

        user = await self.users.get_by_id(user_id)
        if user is None:
            raise LookupError("User not found.")

        entry = FrustrationEntry(
            author=user,
            message=message,
            source=source,
            intensity=intensity,
            tags=normalize_tags(tags),
            agent_name=clean_text(agent_name).strip()[:80] if agent_name else None,
        )
        await self.frustrations.add(entry)
        return frustration_dto(entry, display_name=user.display_name, reactions={})

    async def list_recent(self, limit: int = 40) -> list[Frustration]:
        limit = max(1, min(limit, 100))
        entries = await self.frustrations.list_recent(limit)
        reactions = await self.frustrations.reaction_counts([entry.id for entry in entries])
        return [
            frustration_dto(
                entry,
                display_name=entry.author.display_name,
                reactions=reactions.get(entry.id, {}),
            )
            for entry in entries
        ]

    async def react(self, frustration_id: str, reaction: str) -> dict[str, int]:
        reaction = reaction.strip().lower()
        if reaction not in VALID_REACTIONS:
            raise ValueError("Unsupported reaction.")

        entry = await self.frustrations.get(frustration_id)
        if entry is None:
            raise LookupError("Frustration not found.")
        await self.frustrations.increment_reaction(frustration_id, reaction)
        return (await self.frustrations.reaction_counts([frustration_id])).get(frustration_id, {})

    async def stats(self) -> StatsResponse:
        total_frustrations = await self.frustrations.total_count()
        average = await self.frustrations.average_intensity()
        top_tags = await self.frustrations.top_tags(8)
        total_users = await self.users.total_count()

        return StatsResponse(
            total_frustrations=total_frustrations,
            total_users=int(total_users or 0),
            average_intensity=round(average, 2),
            top_tags=top_tags,
        )
