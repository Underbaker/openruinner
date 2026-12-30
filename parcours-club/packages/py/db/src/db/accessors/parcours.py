from uuid import UUID

from sqlalchemy import select

from db.engine import get_session_maker
from db.models.parcours import Parcours


async def list_parcours() -> list[Parcours]:
    async with get_session_maker()() as session:
        result = await session.execute(select(Parcours).order_by(Parcours.created_at, Parcours.name))
        return list(result.scalars().all())


async def add_parcours(parcours: Parcours) -> Parcours:
    async with get_session_maker()() as session:
        session.add(parcours)
        await session.commit()
        await session.refresh(parcours)
        return parcours


async def get_parcours(parcours_id: UUID) -> Parcours | None:
    async with get_session_maker()() as session:
        return await session.get(Parcours, parcours_id)


async def delete_parcours(parcours_id: UUID) -> bool:
    async with get_session_maker()() as session:
        parcours = await session.get(Parcours, parcours_id)
        if parcours is None:
            return False
        await session.delete(parcours)
        await session.commit()
        return True
