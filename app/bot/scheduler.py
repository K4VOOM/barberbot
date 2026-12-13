import asyncio
import logging
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from aiogram import Bot
from aiogram.exceptions import TelegramForbiddenError, TelegramRetryAfter
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from app.config import settings
from app.db.session import async_session
from app.db.models import User
from app.services.reminders import (
    get_24h_reminders, get_2h_reminders, get_review_requests,
    get_comeback_candidates, mark_reminder, mark_review_asked, mark_comeback_sent,
)
from app.bot.handlers.schedule_actions import ReminderCb, ReviewCb
from app.bot.keyboards.menu import MenuCb

logger = logging.getLogger(__name__)
KYIV = ZoneInfo("Europe/Kyiv")


async def _send(bot: Bot, chat_id: int, text: str, reply_markup=None) -> bool:
    try:
        await bot.send_message(chat_id, text, reply_markup=reply_markup)
        await asyncio.sleep(0.05)
        return True
    except TelegramForbiddenError:
        return False
    except TelegramRetryAfter as exc:
        await asyncio.sleep(exc.retry_after)
        try:
            await bot.send_message(chat_id, text, reply_markup=reply_markup)
            return True
        except Exception:
            return False


async def tick(bot: Bot, now: datetime | None = None) -> None:
    now = now or datetime.now(timezone.utc)

    try:
        async with async_session() as session:
            for kind, items in (
                ("24h", await get_24h_reminders(session, now)),
                ("2h", await get_2h_reminders(session, now)),
            ):
                for booking in items:
                    user = await session.get(User, booking.user_id) if booking.user_id else None
                    if user is None:
                        continue
                    keyboard = InlineKeyboardMarkup(inline_keyboard=[
                        [InlineKeyboardButton(text="Підтверджую", callback_data=ReminderCb(action="confirm", booking_id=booking.id).pack())],
                        [InlineKeyboardButton(text="Скасувати", callback_data=ReminderCb(action="cancel", booking_id=booking.id).pack())],
                    ])
                    sent = await _send(bot, user.telegram_id, f"Нагадування про запис #{booking.id}", keyboard)
                    if sent:
                        await mark_reminder(session, booking, kind, now)
                    else:
                        user.is_active = False
                        await mark_reminder(session, booking, kind, now)
                await session.commit()

            delay = settings.review_delay_min
            for booking in await get_review_requests(session, now, delay):
                if not booking.user_id:
                    continue
                user = await session.get(User, booking.user_id)
                if not user:
                    continue
                buttons = [[InlineKeyboardButton(text=str(r), callback_data=ReviewCb(booking_id=booking.id, rating=r).pack()) for r in range(1, 6)]]
                sent = await _send(bot, user.telegram_id, "Як вам стрижка? Оцініть від 1 до 5", InlineKeyboardMarkup(inline_keyboard=buttons))
                if sent:
                    await mark_review_asked(session, booking, now)
                else:
                    user.is_active = False
                    await mark_review_asked(session, booking, now)
            await session.commit()

            local = now.astimezone(KYIV)
            if 10 <= local.hour < 20:
                for user, booking, master in await get_comeback_candidates(session, now):
                    keyboard = InlineKeyboardMarkup(inline_keyboard=[
                        [InlineKeyboardButton(text="Записатися", callback_data=MenuCb(action="booking").pack())]
                    ])
                    sent = await _send(bot, user.telegram_id, f"Повернімося до майстра {master.name}?", keyboard)
                    if sent:
                        await mark_comeback_sent(session, booking, now)
                    else:
                        user.is_active = False
                        await mark_comeback_sent(session, booking, now)
                await session.commit()
    except Exception:
        logger.exception("Scheduler tick failed")
        try:
            await bot.send_message(settings.alert_chat_id, "Помилка планувальника: tick не завершився")
        except Exception:
            logger.exception("Failed to send scheduler alert")


async def daily_report(bot: Bot) -> None:
    now = datetime.now(timezone.utc)
    local = now.astimezone(KYIV)
    async with async_session() as session:
        from sqlalchemy import select, func
        from app.db.models import Booking, Review
        today_start = datetime.combine(local.date(), datetime.min.time(), tzinfo=KYIV).astimezone(timezone.utc)
        result = await session.execute(select(Booking.status, func.count(Booking.id)).where(Booking.created_at >= today_start).group_by(Booking.status))
        statuses = dict(result.all())
        rating = await session.execute(select(func.avg(Review.rating)).join(Booking, Booking.id == Review.booking_id).where(Booking.done_at >= today_start))
        avg = rating.scalar_one_or_none()
        text = f"Щоденний звіт за {local.strftime('%d.%m.%Y')}\nЗаписи: {statuses}\nСередня оцінка: {round(float(avg or 0), 2)}"
        await bot.send_message(settings.alert_chat_id, text)


def build_scheduler(bot: Bot) -> AsyncIOScheduler:
    scheduler = AsyncIOScheduler(timezone="UTC")
    scheduler.add_job(tick, "interval", minutes=1, args=[bot], max_instances=1, coalesce=True, misfire_grace_time=60)
    scheduler.add_job(daily_report, CronTrigger(hour=21, minute=0, timezone=KYIV), args=[bot])
    return scheduler