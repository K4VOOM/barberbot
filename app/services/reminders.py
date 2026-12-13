from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Booking, Master, User


def utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


async def get_24h_reminders(session: AsyncSession, now: datetime, limit: int = 100) -> list[Booking]:
    now = utc(now)
    result = await session.execute(
        select(Booking).where(
            Booking.status.in_(("new", "confirmed")),
            Booking.remind_24h_at.is_(None),
            Booking.starts_at <= now + timedelta(hours=24),
            Booking.starts_at > now,
        ).with_for_update(skip_locked=True).limit(limit)
    )
    return list(result.scalars())


async def get_2h_reminders(session: AsyncSession, now: datetime, limit: int = 100) -> list[Booking]:
    now = utc(now)
    result = await session.execute(
        select(Booking).where(
            Booking.status.in_(("new", "confirmed")),
            Booking.remind_2h_at.is_(None),
            Booking.starts_at <= now + timedelta(hours=2, minutes=15),
            Booking.starts_at > now,
        ).with_for_update(skip_locked=True).limit(limit)
    )
    return list(result.scalars())


async def get_review_requests(session: AsyncSession, now: datetime, delay_min: int, limit: int = 100) -> list[Booking]:
    now = utc(now)
    cutoff = now - timedelta(minutes=delay_min)
    result = await session.execute(
        select(Booking).where(
            Booking.status == "done",
            Booking.done_at.is_not(None),
            Booking.done_at <= cutoff,
            Booking.review_asked_at.is_(None),
        ).with_for_update(skip_locked=True).limit(limit)
    )
    return list(result.scalars())


async def get_comeback_candidates(session: AsyncSession, now: datetime, limit: int = 100) -> list[tuple[User, Booking, Master]]:
    now = utc(now)
    oldest = now - timedelta(days=35)
    newest = now - timedelta(days=28)
    result = await session.execute(
        select(User, Booking, Master)
        .join(Booking, Booking.user_id == User.id)
        .join(Master, Master.id == Booking.master_id)
        .where(
            Booking.status == "done",
            Booking.done_at.is_not(None),
            Booking.done_at >= oldest,
            Booking.done_at <= newest,
            Booking.comeback_sent_at.is_(None),
        )
        .with_for_update(skip_locked=True)
        .limit(limit)
    )
    candidates = []
    for user, booking, master in result.all():
        active = await session.execute(
            select(Booking.id).where(
                Booking.user_id == user.id,
                Booking.status.in_(("new", "confirmed")),
                Booking.starts_at > now,
            ).limit(1)
        )
        if active.scalar_one_or_none() is not None:
            continue

        latest_done = await session.execute(
            select(Booking.id).where(
                Booking.user_id == user.id,
                Booking.status == "done",
                Booking.done_at.is_not(None),
            ).order_by(Booking.done_at.desc()).limit(1)
        )
        if latest_done.scalar_one_or_none() != booking.id:
            continue
        candidates.append((user, booking, master))
    return candidates


async def mark_reminder(session: AsyncSession, booking: Booking, kind: str, at: datetime) -> None:
    setattr(booking, "remind_24h_at" if kind == "24h" else "remind_2h_at", utc(at))
    await session.flush()


async def mark_review_asked(session: AsyncSession, booking: Booking, at: datetime) -> None:
    booking.review_asked_at = utc(at)
    await session.flush()


async def mark_comeback_sent(session: AsyncSession, booking: Booking, at: datetime) -> None:
    booking.comeback_sent_at = utc(at)
    await session.flush()