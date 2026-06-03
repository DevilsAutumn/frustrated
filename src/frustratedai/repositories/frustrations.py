from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from frustratedai.db.models import FrustrationEntry, Reaction


class FrustrationRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def add(self, entry: FrustrationEntry) -> None:
        self.session.add(entry)
        await self.session.flush()

    async def get(self, frustration_id: str) -> FrustrationEntry | None:
        return await self.session.get(FrustrationEntry, frustration_id)

    async def list_recent(self, limit: int) -> list[FrustrationEntry]:
        result = await self.session.execute(
            select(FrustrationEntry)
            .options(selectinload(FrustrationEntry.author))
            .order_by(FrustrationEntry.created_at.desc(), FrustrationEntry.id.desc())
            .limit(limit)
        )
        return list(result.scalars().all())

    async def reaction_counts(self, frustration_ids: list[str]) -> dict[str, dict[str, int]]:
        if not frustration_ids:
            return {}
        result = await self.session.execute(
            select(Reaction).where(Reaction.frustration_id.in_(frustration_ids))
        )
        grouped: dict[str, dict[str, int]] = {}
        for reaction in result.scalars():
            grouped.setdefault(reaction.frustration_id, {})[reaction.reaction] = reaction.count
        return grouped

    async def increment_reaction(self, frustration_id: str, reaction_name: str) -> None:
        # Atomic upsert: a read-modify-write here loses increments under
        # concurrency and, on Postgres, races two INSERTs into a unique-constraint
        # violation. "INSERT ... ON CONFLICT DO UPDATE SET count = count + 1" lets
        # the database serialize concurrent reactions into a correct running total.
        insert = pg_insert if self.session.bind.dialect.name == "postgresql" else sqlite_insert
        stmt = insert(Reaction).values(
            frustration_id=frustration_id,
            reaction=reaction_name,
            count=1,
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=[Reaction.frustration_id, Reaction.reaction],
            set_={"count": Reaction.count + 1},
        )
        await self.session.execute(stmt)

    async def total_count(self) -> int:
        return int(await self.session.scalar(select(func.count(FrustrationEntry.id))) or 0)

    async def average_intensity(self) -> float:
        value = await self.session.scalar(
            select(func.coalesce(func.avg(FrustrationEntry.intensity), 0))
        )
        return float(value or 0)

    async def top_tags(self, limit: int = 8) -> list[tuple[str, int]]:
        # Count tag frequencies in the database instead of loading every row's
        # tags into Python. The tags live in a JSON array column, so the
        # set-returning function differs by dialect.
        if self.session.bind.dialect.name == "postgresql":
            tag = func.json_array_elements_text(FrustrationEntry.tags).column_valued("tag")
        else:  # sqlite (and anything else exposing json_each)
            tag = func.json_each(FrustrationEntry.tags).table_valued(
                "value", joins_implicitly=True
            ).c.value
        stmt = (
            select(tag.label("tag"), func.count().label("n"))
            .select_from(FrustrationEntry)
            .group_by(tag)
            .order_by(func.count().desc(), tag.asc())
            .limit(limit)
        )
        rows = await self.session.execute(stmt)
        return [(row.tag, int(row.n)) for row in rows]
