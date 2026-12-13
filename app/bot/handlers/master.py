from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from aiogram import Router
from aiogram.filters import Command
from aiogram.types import Message
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Booking, Master, Service, User

router = Router()
TZ = ZoneInfo("Europe/Kyiv")


@router.message(Command("my_day"))
async def my_day(message: Message, session: AsyncSession) -> None:
    result = await session.execute(select(Master).where(Master.telegram_id == message.from_user.id, Master.is_active == True))
    master = result.scalar_one_or_none()
    if master is None:
        await message.answer("Панель майстра недоступна")
        return

    today = datetime.now(TZ).date()
    start = datetime.combine(today, datetime.min.time(), TZ).astimezone(timezone.utc)
    end = datetime.combine(today + timedelta(days=2), datetime.min.time(), TZ).astimezone(timezone.utc)
    result = await session.execute(
        select(Booking).where(Booking.master_id == master.id, Booking.starts_at >= start, Booking.starts_at < end,
                              Booking.status.in_(("new", "confirmed"))).order_by(Booking.starts_at)
    )
    lines = ["Записи майстра на сьогодні та завтра:"]
    found = False
    for booking in result.scalars():
        found = True
        service = await session.get(Service, booking.service_id)
        name = booking.guest_name
        if name is None and booking.user_id:
            user = await session.get(User, booking.user_id)
            name = user.name if user else "Клієнт"
        local = booking.starts_at.astimezone(TZ)
        lines.append(f"{local.strftime('%d.%m %H:%M')} — {name or 'Клієнт'} — {service.name_uk}")
    if not found:
        lines.append("На найближчі два дні записів немає")
    await message.answer("\n".join(lines))
