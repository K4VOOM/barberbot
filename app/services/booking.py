from datetime import datetime, timedelta, timezone

from zoneinfo import ZoneInfo

from sqlalchemy import select, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Booking, Master, MasterService, Service, User, Branch, Setting
from app.services.errors import (
    SlotTakenError,
    InvalidTransition,
    NotFoundError,
    ValidationFailed,
)
from app.services.slots import get_slots_for_day
from app.services.bonuses import accrue_cashback, accrue_referral, refund

KYIV = ZoneInfo("Europe/Kyiv")


async def create_booking(
    session: AsyncSession,
    user_id: int,
    master_id: int,
    service_id: int,
    starts_at: datetime,
    is_hot: bool = False,
) -> Booking:
    if starts_at.tzinfo is None:
        starts_at = starts_at.replace(tzinfo=timezone.utc)
    else:
        starts_at = starts_at.astimezone(timezone.utc)

    service = await session.get(Service, service_id)
    if service is None or not service.is_active:
        raise NotFoundError("Service not found")

    master = await session.get(Master, master_id)
    if master is None or not master.is_active:
        raise NotFoundError("Master not found")

    master_service = await session.execute(
        select(MasterService).where(
            MasterService.master_id == master_id,
            MasterService.service_id == service_id,
        )
    )
    if master_service.scalar_one_or_none() is None:
        raise ValidationFailed("service", "Master does not provide this service")

    user = await session.get(User, user_id)
    if user is None:
        raise NotFoundError("User not found")

    if await get_active_booking_count(session, user_id) >= 3:
        raise ValidationFailed("booking", "Maximum of 3 active bookings")

    free_slots = await get_slots_for_day(
        session, master_id, service_id, starts_at.astimezone(KYIV).date()
    )
    if starts_at not in free_slots:
        raise SlotTakenError()

    if is_hot:
        discount_setting = await session.get(Setting, "hot_window_discount_percent")
        try:
            percent = int(discount_setting.value) if discount_setting else 10
        except (TypeError, ValueError):
            percent = 10
        discount = round(service.price * percent / 100)
    else:
        discount = 0

    now = datetime.now(timezone.utc)
    delta = starts_at - now
    remind_24 = now if delta <= timedelta(hours=24) else None
    remind_2 = now if delta <= timedelta(hours=2, minutes=15) else None

    booking = Booking(
        user_id=user_id,
        master_id=master_id,
        service_id=service_id,
        branch_id=master.branch_id,
        starts_at=starts_at,
        ends_at=starts_at + timedelta(minutes=service.duration_min),
        price=service.price,
        discount=discount,
        bonus_used=0,
        status="confirmed",
        is_hot=is_hot,
        remind_24h_at=remind_24,
        remind_2h_at=remind_2,
    )
    session.add(booking)

    try:
        async with session.begin_nested():
            await session.flush()
    except IntegrityError as exc:
        raise SlotTakenError() from exc

    return booking


async def get_active_booking_count(session: AsyncSession, user_id: int) -> int:
    result = await session.execute(
        select(func.count(Booking.id)).where(
            Booking.user_id == user_id,
            Booking.status.in_(("new", "confirmed")),
            Booking.starts_at >= func.now(),
        )
    )
    return int(result.scalar_one() or 0)


async def cancel_booking(session: AsyncSession, booking_id: int, now: datetime, user_id: int | None = None) -> Booking:
    booking = await session.get(Booking, booking_id)
    if booking is None:
        raise InvalidTransition("Booking not found")
    if user_id is not None and booking.user_id != user_id:
        raise InvalidTransition("Booking belongs to another user")
    if booking.status not in ("new", "confirmed"):
        raise InvalidTransition("Booking is already final")

    setting = await session.get(Setting, "cancel_window_hours")
    try:
        hours = int(setting.value) if setting is not None else 2
    except (TypeError, ValueError):
        hours = 2

    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    else:
        now = now.astimezone(timezone.utc)
    starts = booking.starts_at
    if starts.tzinfo is None:
        starts = starts.replace(tzinfo=timezone.utc)
    else:
        starts = starts.astimezone(timezone.utc)

    if starts - now < timedelta(hours=hours):
        raise InvalidTransition("Cancellation window is closed")

    booking.status = "cancelled"
    await refund(session, booking)
    await session.flush()

    return booking


async def transfer_booking(
    session: AsyncSession,
    booking_id: int,
    user_id: int,
    master_id: int,
    service_id: int,
    starts_at: datetime,
) -> tuple[Booking, Booking]:
    old = await session.get(Booking, booking_id)
    if old is None or old.user_id != user_id:
        raise InvalidTransition("Booking not found")
    try:
        async with session.begin_nested():
            await cancel_booking(session, booking_id, datetime.now(timezone.utc), user_id)
            new = await create_booking(session, user_id, master_id, service_id, starts_at)
            await session.flush()
    except Exception:
        raise
    return old, new


async def change_status(session: AsyncSession, booking_id: int, new_status: str, now: datetime | None = None) -> Booking:
    booking = await session.get(Booking, booking_id)
    if booking is None:
        raise InvalidTransition("Booking not found")
    allowed = {
        "new": {"confirmed", "cancelled"},
        "confirmed": {"done", "no_show", "cancelled"},
    }
    if new_status not in allowed.get(booking.status, set()) and booking.status != new_status:
        raise InvalidTransition(f"Cannot change {booking.status} to {new_status}")
    if booking.status == new_status:
        return booking
    booking.status = new_status
    if new_status == "done":
        booking.done_at = now or datetime.now(timezone.utc)
        await accrue_cashback(session, booking)
        await accrue_referral(session, booking)
    elif new_status == "cancelled":
        await refund(session, booking)
    await session.flush()
    return booking


async def create_guest_booking(
    session: AsyncSession,
    master_id: int,
    service_id: int,
    starts_at: datetime,
    guest_name: str,
    guest_phone: str,
) -> Booking:
    starts_at = starts_at.astimezone(timezone.utc) if starts_at.tzinfo else starts_at.replace(tzinfo=timezone.utc)
    service = await session.get(Service, service_id)
    master = await session.get(Master, master_id)
    if service is None or not service.is_active or master is None or not master.is_active:
        raise NotFoundError("Master or service not found")
    relation = await session.execute(select(MasterService).where(MasterService.master_id == master_id, MasterService.service_id == service_id))
    if relation.scalar_one_or_none() is None:
        raise ValidationFailed("service", "Master does not provide this service")
    free_slots = await get_slots_for_day(session, master_id, service_id, starts_at.astimezone(KYIV).date())
    if starts_at not in free_slots:
        raise SlotTakenError()
    booking = Booking(
        user_id=None,
        master_id=master_id,
        service_id=service_id,
        branch_id=master.branch_id,
        starts_at=starts_at,
        ends_at=starts_at + timedelta(minutes=service.duration_min),
        price=service.price,
        discount=0,
        bonus_used=0,
        status="confirmed",
        guest_name=guest_name,
        guest_phone=guest_phone,
        is_hot=False,
    )
    session.add(booking)
    try:
        async with session.begin_nested():
            await session.flush()
    except IntegrityError as exc:
        raise SlotTakenError() from exc
    return booking
