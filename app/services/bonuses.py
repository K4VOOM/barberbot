from datetime import datetime, timezone

from sqlalchemy import select, func, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import BonusTransaction, Booking, Setting, User


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


async def _setting(session: AsyncSession, key: str, default: int) -> int:
    row = await session.get(Setting, key)
    try:
        return int(row.value) if row else default
    except (TypeError, ValueError):
        return default


async def _add_transaction(session: AsyncSession, user: User, amount: int,
                            reason: str, booking_id: int | None = None) -> bool:
    if amount == 0:
        return False
    existing = await session.execute(
        select(BonusTransaction.id).where(
            BonusTransaction.user_id == user.id,
            BonusTransaction.booking_id == booking_id,
            BonusTransaction.reason == reason,
        )
    ) if booking_id is not None else None
    if existing is not None and existing.scalar_one_or_none() is not None:
        return False

    try:
        async with session.begin_nested():
            tx = BonusTransaction(user_id=user.id, booking_id=booking_id,
                                   amount=amount, reason=reason)
            session.add(tx)
            await session.flush()
            result = await session.execute(
                update(User).where(User.id == user.id)
                .values(bonus_balance=User.bonus_balance + amount)
                .returning(User.bonus_balance)
            )
            balance = result.scalar_one_or_none()
            if balance is None:
                return False
            user.bonus_balance = balance
            await session.flush()
        return True
    except IntegrityError:
        return False


async def accrue_cashback(session: AsyncSession, booking: Booking) -> bool:
    if booking.user_id is None:
        return False
    user = await session.get(User, booking.user_id)
    if user is None:
        return False
    percent = await _setting(session, "cashback_percent", 5)
    base = max(0, booking.price - booking.discount - booking.bonus_used)
    amount = base * percent // 100
    return await _add_transaction(session, user, amount, "cashback", booking.id)


async def accrue_referral(session: AsyncSession, booking: Booking) -> bool:
    if booking.user_id is None:
        return False
    user = await session.get(User, booking.user_id)
    if user is None or user.referrer_id is None or user.referrer_id == user.id:
        return False

    previous_done = await session.execute(
        select(func.count(Booking.id)).where(
            Booking.user_id == user.id,
            Booking.status == "done",
            Booking.id != booking.id,
        )
    )
    if int(previous_done.scalar_one() or 0) > 0:
        return False

    referrer = await session.get(User, user.referrer_id)
    if referrer is None:
        return False
    amount = await _setting(session, "referral_bonus", 100)
    return await _add_transaction(session, referrer, amount, "referral", booking.id)


async def spend(session: AsyncSession, user: User, booking: Booking, amount: int) -> bool:
    if amount <= 0:
        return False
    max_allowed = min(user.bonus_balance, (booking.price - booking.discount) // 2)
    amount = min(amount, max_allowed)
    if amount <= 0:
        return False

    try:
        async with session.begin_nested():
            result = await session.execute(
                update(User).where(User.id == user.id, User.bonus_balance >= amount)
                .values(bonus_balance=User.bonus_balance - amount)
                .returning(User.bonus_balance)
            )
            balance = result.scalar_one_or_none()
            if balance is None:
                return False
            tx = BonusTransaction(user_id=user.id, booking_id=booking.id,
                                  amount=-amount, reason="spend")
            session.add(tx)
            await session.flush()
            booking.bonus_used = amount
            user.bonus_balance = balance
        return True
    except IntegrityError:
        return False


async def refund(session: AsyncSession, booking: Booking) -> bool:
    if booking.user_id is None or booking.bonus_used <= 0:
        return False
    user = await session.get(User, booking.user_id)
    if user is None:
        return False
    amount = booking.bonus_used
    ok = await _add_transaction(session, user, amount, "refund", booking.id)
    if ok:
        booking.bonus_used = 0
    return ok


async def adjust(session: AsyncSession, user: User, amount: int,
                 reason: str = "manual", admin_id: int | None = None,
                 booking_id: int | None = None) -> bool:
    if amount == 0:
        return False
    if amount < 0 and user.bonus_balance + amount < 0:
        return False
    return await _add_transaction(session, user, amount, reason, booking_id)


async def get_status(session: AsyncSession, user: User) -> tuple[str, int]:
    result = await session.execute(select(func.count(Booking.id)).where(
        Booking.user_id == user.id, Booking.status == "done"
    ))
    done = int(result.scalar_one() or 0)
    if done >= 10:
        return "VIP", max(0, 10 - done)
    if done >= 3:
        return "Звичайний", max(0, 10 - done)
    return "Новачок", max(0, 3 - done)