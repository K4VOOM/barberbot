from aiogram import F, Router
from aiogram.filters.callback_data import CallbackData
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.keyboards.menu import MenuCb
from app.config import settings
from app.db.models import BonusTransaction, User
from app.services.bonuses import get_status, adjust

router = Router()


class BonusAdminCb(CallbackData, prefix="bonusadmin"):
    action: str
    user_id: int = 0


class BonusAdjust(StatesGroup):
    amount = State()
    reason = State()


@router.callback_query(MenuCb.filter(F.action == "bonuses"))
async def bonuses_screen(callback: CallbackQuery, session: AsyncSession, user: User | None, bot) -> None:
    if user is None:
        await callback.answer("Почніть з /start", show_alert=True)
        return

    status, next_level = await get_status(session, user)
    transactions = await session.execute(
        select(BonusTransaction).where(BonusTransaction.user_id == user.id)
        .order_by(BonusTransaction.created_at.desc()).limit(10)
    )
    lines = [f"Баланс: {user.bonus_balance} грн", f"Статус: {status}"]
    if next_level:
        lines.append(f"До наступного рівня: {next_level} візитів")
    invited = await session.execute(select(func.count(User.id)).where(User.referrer_id == user.id))
    invited_count = int(invited.scalar_one() or 0)
    lines.append(f"Запрошено: {invited_count}")

    for tx in transactions.scalars():
        sign = "+" if tx.amount > 0 else ""
        lines.append(f"{sign}{tx.amount} грн — {tx.reason}")

    me = await bot.me()
    link = f"https://t.me/{me.username}?start=ref{user.telegram_id}"
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="Поділитися", url=f"https://t.me/share/url?url={link}")],
        [InlineKeyboardButton(text="Назад", callback_data=MenuCb(action="back").pack())],
    ])
    await callback.message.edit_text("\n".join(lines) + f"\nРеферальне посилання:\n{link}", reply_markup=keyboard)
    await callback.answer()


@router.callback_query(BonusAdminCb.filter(F.action == "adjust"))
async def start_adjust(callback: CallbackQuery, callback_data: BonusAdminCb,
                       state: FSMContext) -> None:
    if callback.from_user.id not in settings.admin_ids:
        await callback.answer("Доступ заборонено", show_alert=True)
        return

    await state.update_data(adjust_user_id=callback_data.user_id)
    await state.set_state(BonusAdjust.amount)
    await callback.message.edit_text("Введіть суму коригування, наприклад 100 або -50")
    await callback.answer()


@router.message(BonusAdjust.amount)
async def adjust_amount(message: Message, state: FSMContext) -> None:
    try:
        amount = int((message.text or "").strip())
    except ValueError:
        await message.answer("Введіть ціле число")
        return
    await state.update_data(adjust_amount=amount)
    await state.set_state(BonusAdjust.reason)
    await message.answer("Введіть причину коригування")


@router.message(BonusAdjust.reason)
async def adjust_reason(message: Message, state: FSMContext, session: AsyncSession) -> None:
    data = await state.get_data()
    user = await session.get(User, int(data["adjust_user_id"]))
    reason = (message.text or "")[:300]
    if user is None:
        await state.clear()
        await message.answer("Клієнта не знайдено")
        return
    ok = await adjust(session, user, int(data["adjust_amount"]), "manual")
    if not ok:
        await session.rollback()
    else:
        await session.commit()
    await state.clear()
    await message.answer("Бонуси скориговано" if ok else "Недостатньо бонусів або некоректна сума")
