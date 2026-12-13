from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Booking, Master, MasterService, Service, User
from app.services.errors import SlotTakenError
from app.services.slots import get_slots_for_day


async def create_booking(
    session: AsyncSession,
    user_id: int,
    master_id: int,
    service_id: int,
    starts_at: datetime,
) -> Booking:
    if starts_at.tzinfo is None:
        starts_at = starts_at.replace(tzinfo=timezone.utc)
    else:
        starts_at = starts_at.astimezone(timezone.utc)

    service = await session.get(Service, service_id)
    if service is None or not service.is_active:
        raise ValueError("Service not found or inactive")

    master = await session.get(Master, master_id)
    if master is None or not master.is_active:
        raise ValueError("Master not found or inactive")

    master_service = await session.execute(
        select(MasterService).where(
            MasterService.master_id == master_id,
            MasterService.service_id == service_id,
        )
    )
    if master_service.scalar_one_or_none() is None:
        raise ValueError("Master does not provide this service")

    user = await session.get(User, user_id)
    if user is None:
        raise ValueError("User not found")

    free_slots = await get_slots_for_day(
        session, master_id, service_id, starts_at.date()
    )
    if starts_at not in free_slots:
        raise SlotTakenError()

    booking = Booking(
        user_id=user_id,
        master_id=master_id,
        service_id=service_id,
        branch_id=master.branch_id,
        starts_at=starts_at,
        ends_at=starts_at + timedelta(minutes=service.duration_min),
        price=service.price,
        discount=0,
        bonus_used=0,
        status="confirmed",
        is_hot=False,
    )
    session.add(booking)

    try:
        await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        raise SlotTakenError() from exc

    return booking

