import re
from datetime import datetime, timezone

from aiogram import F, Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, KeyboardButton, Message, ReplyKeyboardMarkup, ReplyKeyboardRemove
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.keyboards.menu import MenuCb, language_keyboard, main_menu
from app.bot.states.onboarding import Onboarding
from app.config import settings
from app.db.models import User
from app.services.slots import get_hot_slots

router = Router()


def menu_translator(lang: str):
    labels = {
        "uk": {
            "menu.booking": "Онлайн-запис", "menu.my_bookings": "Мої записи",
            "menu.branches": "Філії та локація", "menu.bonuses": "Бонуси та рефералка",
            "menu.status": "Статус роботи", "menu.admin": "Зв’язатися з адміністратором",
            "menu.language": "Мова / Language",
        },
        "en": {
            "menu.booking": "Book an appointment", "menu.my_bookings": "My appointments",
            "menu.branches": "Branches and location", "menu.bonuses": "Bonuses and referrals",
            "menu.status": "Business status", "menu.admin": "Contact the administrator",
            "menu.language": "Language",
        },
    }
    return lambda key: labels[lang].get(key, key)


@router.message(CommandStart())
async def command_start_handler(
    message: Message,
    command: CommandObject,
    state: FSMContext,
    session: AsyncSession,
    user: User | None,
    t,
) -> None:
    await state.clear()
    if user is not None:
        hot = await get_hot_slots(session, datetime.now(timezone.utc))
        await message.answer(t("greeting", name=user.name), reply_markup=main_menu(t, show_hot=bool(hot)))
        return

    referrer_id: int | None = None
    args = (command.args or "").strip()
    match = re.fullmatch(r"ref(\d+)", args)
    if match:
        telegram_id = int(match.group(1))
        if telegram_id != message.from_user.id:
            result = await session.execute(select(User).where(User.telegram_id == telegram_id))
            referrer = result.scalar_one_or_none()
            if referrer is not None:
                referrer_id = referrer.id

    await state.update_data(referrer_id=referrer_id)
    await state.set_state(Onboarding.language)
    await message.answer(
        t("language.choose"),
        reply_markup=language_keyboard(t),
    )


@router.callback_query(Onboarding.language, MenuCb.filter(F.action.in_({"set_lang_uk", "set_lang_en"})))
async def choose_language(callback: CallbackQuery, callback_data: MenuCb, state: FSMContext) -> None:
    lang = "en" if callback_data.action == "set_lang_en" else "uk"
    await state.update_data(language=lang)
    await state.set_state(Onboarding.contact)

    text = "Share your phone number using the button below." if lang == "en" else "Надішліть свій номер телефону кнопкою нижче."
    keyboard = ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="Поділитися номером" if lang == "uk" else "Share phone number", request_contact=True)]],
        resize_keyboard=True,
        one_time_keyboard=True,
    )
    await callback.message.edit_text(text)
    await callback.message.answer(text, reply_markup=keyboard)
    await callback.answer()


@router.message(Onboarding.contact, F.contact)
async def receive_contact(message: Message, state: FSMContext, session: AsyncSession) -> None:
    contact = message.contact
    if contact.user_id != message.from_user.id:
        await message.answer("Надішліть свій власний контакт.", reply_markup=ReplyKeyboardMarkup(
            keyboard=[[KeyboardButton(text="Поділитися номером", request_contact=True)]],
            resize_keyboard=True,
            one_time_keyboard=True,
        ))
        return

    data = await state.get_data()
    lang = data.get("language", "uk")
    name = message.from_user.full_name or (message.from_user.first_name or str(message.from_user.id))
    new_user = User(
        telegram_id=message.from_user.id,
        name=name,
        phone=contact.phone_number,
        language=lang,
        referrer_id=data.get("referrer_id"),
        bonus_balance=0,
        is_active=True,
    )
    session.add(new_user)
    await session.flush()
    await state.clear()

    await message.answer("Готово!" if lang == "uk" else "Done!", reply_markup=ReplyKeyboardRemove())
    await message.answer(
        "Вітаємо, " + name + "!" if lang == "uk" else "Welcome, " + name + "!",
        reply_markup=main_menu(menu_translator(lang), show_hot=bool(await get_hot_slots(session, datetime.now(timezone.utc)))),
    )


@router.callback_query(MenuCb.filter(F.action == "language"))
async def open_language(callback: CallbackQuery, callback_data: MenuCb, t) -> None:
    await callback.message.edit_text(t("language.choose"), reply_markup=language_keyboard(t))
    await callback.answer()


@router.callback_query(MenuCb.filter(F.action.in_({"set_lang_uk", "set_lang_en"})))
async def switch_language(callback: CallbackQuery, callback_data: MenuCb, session: AsyncSession, user: User | None, t) -> None:
    if user is None:
        await callback.answer("Сесія застаріла, почніть заново", show_alert=True)
        return

    lang = "en" if callback_data.action == "set_lang_en" else "uk"
    user.language = lang
    await session.flush()

    text = "Welcome" if lang == "en" else "Головне меню"
    hot = await get_hot_slots(session, datetime.now(timezone.utc))
    await callback.message.edit_text(text, reply_markup=main_menu(menu_translator(lang), show_hot=bool(hot)))
    await callback.answer()


@router.message(F.from_user.id.in_(settings.admin_ids), Command("ping"))
async def command_ping_handler(message: Message) -> None:
    await message.answer("pong")


@router.message(F.from_user.id.in_(settings.admin_ids), Command("dbcheck"))
async def command_dbcheck_handler(message: Message, session: AsyncSession) -> None:
    result = await session.execute(text("SELECT 1"))
    await message.answer(f"SELECT 1 = {result.scalar_one()}")


@router.message(F.from_user.id.in_(settings.admin_ids), Command("boom"))
async def command_boom_handler(message: Message) -> None:
    raise RuntimeError("Boom!")