from aiogram import F, Router
from aiogram.filters.callback_data import CallbackData
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Booking, Master, Review, Branch, User
from app.config import settings
from app.bot.keyboards.menu import MenuCb
from app.services.slots import get_hot_slots
from zoneinfo import ZoneInfo

router = Router()


class ReviewCb(CallbackData, prefix="review"):
    booking_id: int
    rating: int


class ReminderCb(CallbackData, prefix="reminder"):
    action: str
    booking_id: int


class HotBookCb(CallbackData, prefix="hotbook"):
    master_id: int
    service_id: int
    starts_at: str


class ReviewComplaint(StatesGroup):
    text = State()


@router.callback_query(ReviewCb.filter())
async def give_review(callback: CallbackQuery, callback_data: ReviewCb, state: FSMContext, session: AsyncSession) -> None:
    existing = await session.execute(select(Review.id).where(Review.booking_id == callback_data.booking_id))
    if existing.scalar_one_or_none() is not None:
        await callback.answer("Оцінку вже збережено", show_alert=True)
        return
    booking = await session.get(Booking, callback_data.booking_id)
    if booking is None:
        await callback.answer("Запис не знайдено", show_alert=True)
        return
    review = Review(booking_id=booking.id, rating=callback_data.rating)
    session.add(review)
    master = await session.get(Master, booking.master_id)
    master.rating = (master.rating * master.rating_count + callback_data.rating) / (master.rating_count + 1)
    master.rating_count += 1
    try:
        await session.flush()
    except IntegrityError:
        await session.rollback()
        await callback.answer("Оцінку вже збережено", show_alert=True)
        return
    await session.commit()

    if callback_data.rating >= 4:
        branch = await session.get(Branch, booking.branch_id)
        url = branch.review_url if branch and branch.review_url else ""
        text = "Дякуємо за оцінку!"
        if url:
            text += f"\nЗалишити відгук: {url}"
        await callback.message.edit_text(text)
    else:
        await state.update_data(review_booking_id=booking.id, review_rating=callback_data.rating)
        await state.set_state(ReviewComplaint.text)
        await callback.message.edit_text("Шкодуємо, що так сталося. Напишіть, що саме не сподобалось:")
    await callback.answer()


@router.message(ReviewComplaint.text)
async def complaint_text(message: Message, state: FSMContext, session: AsyncSession) -> None:
    data = await state.get_data()
    booking = await session.get(Booking, int(data["review_booking_id"]))
    review = await session.execute(select(Review).where(Review.booking_id == booking.id))
    review_obj = review.scalar_one_or_none()
    if review_obj:
        review_obj.comment = (message.text or "")[:1000]
        await session.flush()
    master = await session.get(Master, booking.master_id) if booking else None
    user = await session.get(User, booking.user_id) if booking and booking.user_id else None
    text = (
        "Скарга на візит\n"
        f"Запис #{booking.id if booking else '-'}\n"
        f"Майстер: {master.name if master else '-'}\n"
        f"Оцінка: {data.get('review_rating')}\n"
        f"Клієнт: {user.name if user else (message.from_user.full_name or '-')}\n"
        f"Телефон: {user.phone if user else '-'}\n"
        f"Коментар: {message.text or '-'}"
    )
    await message.bot.send_message(settings.manager_chat_id, text)
    await session.commit()
    await state.clear()
    await message.answer("Дякуємо. Ми передали ваше повідомлення адміністратору.")


@router.callback_query(ReminderCb.filter())
async def reminder_action(callback: CallbackQuery, callback_data: ReminderCb, session: AsyncSession) -> None:
    booking = await session.get(Booking, callback_data.booking_id)
    if booking is None:
        await callback.answer("Запис не знайдено", show_alert=True)
        return
    if callback_data.action == "confirm":
        if booking.status == "new":
            booking.status = "confirmed"
            await session.commit()
        await callback.answer("Запис підтверджено", show_alert=True)
    else:
        await callback.answer("Скасування доступне в розділі «Мої записи»", show_alert=True)


@router.callback_query(MenuCb.filter(F.action == "hot"))
async def show_hot(callback: CallbackQuery, session: AsyncSession) -> None:
    from datetime import datetime, timezone
    hot = await get_hot_slots(session, datetime.now(timezone.utc))
    if not hot:
        await callback.answer("Гарячих вікон зараз немає", show_alert=True)
        return
    rows = []
    for master_id, service_id, slot, price in hot[:20]:
        from app.db.models import Master, Service
        master = await session.get(Master, master_id)
        service = await session.get(Service, service_id)
        local = slot.astimezone(ZoneInfo(settings.timezone))
        discount_setting = await session.get(__import__("app.db.models", fromlist=["Setting"]).Setting, "hot_window_discount_percent")
        percent = int(discount_setting.value) if discount_setting else 10
        text = f"{master.name if master else '-'} · {service.name_uk if service else '-'} · {local.strftime('%d.%m %H:%M')} · -{percent}%"
        rows.append([InlineKeyboardButton(
            text=text,
            callback_data=HotBookCb(
                master_id=master_id,
                service_id=service_id,
                starts_at=slot.astimezone(timezone.utc).isoformat(),
            ).pack(),
        )])
    await callback.message.edit_text("Гарячі вікна:", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await callback.answer()


@router.callback_query(HotBookCb.filter())
async def book_hot_slot(callback: CallbackQuery, callback_data: HotBookCb,
                        session: AsyncSession, user: User | None) -> None:
    if user is None:
        await callback.answer("Почніть з /start", show_alert=True)
        return
    starts = datetime.fromisoformat(callback_data.starts_at)
    if starts.tzinfo is None:
        starts = starts.replace(tzinfo=ZoneInfo("UTC"))
    try:
        from app.services.booking import create_booking
        booking = await create_booking(
            session, user.id, callback_data.master_id,
            callback_data.service_id, starts, is_hot=True,
        )
        await session.commit()
        local = booking.starts_at.astimezone(ZoneInfo(settings.timezone))
        await callback.message.edit_text(
            f"Гаряче вікно заброньовано: {local.strftime('%d.%m.%Y %H:%M')}\n"
            f"Знижка зафіксована: {booking.discount} грн"
        )
        await callback.answer("Запис підтверджено", show_alert=True)
    except Exception:
        await session.rollback()
        await callback.answer("Час щойно зайняли або вікно втратило актуальність", show_alert=True)