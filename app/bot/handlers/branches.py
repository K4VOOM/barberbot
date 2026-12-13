import html
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from aiogram import F, Router
from aiogram.filters.callback_data import CallbackData
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.keyboards.menu import BranchCb, MenuCb, main_menu
from app.bot.states.contact import AdminReply, ContactAdmin
from app.config import settings
from app.db.models import Branch, User
from app.services.slots import get_hot_slots

router = Router()


class ReplyCb(CallbackData, prefix="reply"):
    branch_id: int
    user_id: int


def render_power(branch: Branch, t) -> str:
    statuses = {
        "power": t("branch.power_on"),
        "generator": t("branch.power_generator"),
        "off": t("branch.power_off"),
    }
    text = statuses.get(branch.power_status, statuses["off"])
    if branch.power_note:
        text += "\n" + branch.power_note
    if branch.power_updated_at:
        updated = branch.power_updated_at
        if updated.tzinfo is None:
            updated = updated.replace(tzinfo=ZoneInfo("UTC"))
        updated = updated.astimezone(ZoneInfo(settings.timezone))
        text += "\n" + t("branch.power_updated", time=updated.strftime("%d.%m.%Y %H:%M"))
    return text


def render_branch(branch: Branch, t) -> str:
    parking = branch.parking_text or t("branch.parking_not_specified")
    return "\n".join([
        f"<b>{html.escape(branch.name)}</b>",
        f"{t('branch.address')}: {html.escape(branch.address)}",
        f"{t('branch.hours')}: {html.escape(branch.work_hours_text)}",
        f"{t('branch.parking')}: {html.escape(parking)}",
        render_power(branch, t),
    ])


def branch_card_keyboard(branch: Branch, t) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    map_buttons: list[InlineKeyboardButton] = []
    if branch.google_url:
        map_buttons.append(InlineKeyboardButton(text=t("branch.google_maps"), url=branch.google_url))
    if branch.apple_url:
        map_buttons.append(InlineKeyboardButton(text=t("branch.apple_maps"), url=branch.apple_url))
    if branch.waze_url:
        map_buttons.append(InlineKeyboardButton(text=t("branch.waze"), url=branch.waze_url))
    if map_buttons:
        rows.append(map_buttons)
    rows.extend([
        [InlineKeyboardButton(text=t("branch.find_us"), callback_data=BranchCb(id=branch.id, action="location").pack())],
        [InlineKeyboardButton(text=t("branch.contact_admin"), callback_data=BranchCb(id=branch.id, action="contact").pack())],
        [InlineKeyboardButton(text=t("menu.back"), callback_data=MenuCb(action="branches").pack())],
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


@router.callback_query(MenuCb.filter(F.action == "branches"))
async def list_branches(callback: CallbackQuery, session: AsyncSession, t) -> None:
    result = await session.execute(select(Branch).where(Branch.is_active == True).order_by(Branch.id))
    branches = list(result.scalars())
    rows = [[InlineKeyboardButton(text=branch.name, callback_data=BranchCb(id=branch.id, action="open").pack())] for branch in branches]
    rows.append([InlineKeyboardButton(text=t("menu.back"), callback_data=MenuCb(action="back").pack())])
    if not branches:
        await callback.answer(t("branch.none"), show_alert=True)
        return
    await callback.message.edit_text(t("booking.choose_branch"), reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await callback.answer()


@router.callback_query(BranchCb.filter(F.action == "open"))
async def open_branch(callback: CallbackQuery, callback_data: BranchCb, session: AsyncSession, t) -> None:
    branch = await session.get(Branch, callback_data.id)
    if branch is None or not branch.is_active:
        await callback.answer(t("branch.not_found"), show_alert=True)
        return
    await callback.message.edit_text(render_branch(branch, t), parse_mode="HTML", reply_markup=branch_card_keyboard(branch, t))
    await callback.answer()


@router.callback_query(MenuCb.filter(F.action == "status"))
async def status_list(callback: CallbackQuery, session: AsyncSession, t) -> None:
    result = await session.execute(select(Branch).where(Branch.is_active == True).order_by(Branch.id))
    branches = list(result.scalars())
    rows = [[InlineKeyboardButton(text=branch.name, callback_data=BranchCb(id=branch.id, action="status").pack())] for branch in branches]
    rows.append([InlineKeyboardButton(text=t("menu.back"), callback_data=MenuCb(action="back").pack())])
    await callback.message.edit_text(t("branch.status_title"), reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await callback.answer()


@router.callback_query(BranchCb.filter(F.action == "status"))
async def status_branch(callback: CallbackQuery, callback_data: BranchCb, session: AsyncSession, t) -> None:
    branch = await session.get(Branch, callback_data.id)
    if branch is None:
        await callback.answer(t("branch.not_found"), show_alert=True)
        return
    await callback.message.edit_text(render_power(branch, t), reply_markup=InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t("menu.back"), callback_data=MenuCb(action="status").pack())]
    ]))
    await callback.answer()


@router.callback_query(BranchCb.filter(F.action == "location"))
async def branch_location(callback: CallbackQuery, callback_data: BranchCb, session: AsyncSession, t) -> None:
    branch = await session.get(Branch, callback_data.id)
    if branch is None:
        await callback.answer(t("branch.not_found"), show_alert=True)
        return
    if branch.photo_file_id:
        await callback.message.answer_photo(branch.photo_file_id)
    elif branch.video_file_id:
        await callback.message.answer_video(branch.video_file_id)
    else:
        parking = branch.parking_text or t("branch.parking_not_specified")
        await callback.message.answer(parking)
    await callback.answer()


@router.callback_query(BranchCb.filter(F.action == "contact"))
async def start_admin_contact(callback: CallbackQuery, callback_data: BranchCb, state: FSMContext, session: AsyncSession, t) -> None:
    branch = await session.get(Branch, callback_data.id)
    if branch is None or branch.admin_telegram_id is None:
        await callback.answer(t("branch.admin_missing"), show_alert=True)
        return
    await state.set_state(ContactAdmin.waiting_text)
    await state.update_data(branch_id=branch.id)
    await callback.message.edit_text(t("branch.contact_request"))
    await callback.answer()


@router.message(ContactAdmin.waiting_text)
async def send_admin_contact(message: Message, state: FSMContext, session: AsyncSession, user: User | None, throttled: bool = False, t=None) -> None:
    if throttled:
        await message.answer(t("branch.throttle"))
        return
    if len(message.text or "") > 1000:
        await message.answer(t("branch.contact_too_long"))
        return

    data = await state.get_data()
    branch = await session.get(Branch, int(data["branch_id"]))
    if branch is None or branch.admin_telegram_id is None:
        await state.clear()
        await message.answer(t("branch.admin_missing"))
        return

    name = html.escape(user.name if user else (message.from_user.full_name or str(message.from_user.id)))
    phone = html.escape(user.phone if user else "—")
    text = (
        f"<b>{t('branch.client_question')}</b>\n"
        f"{t('branch.address')}: {html.escape(branch.address)}\n"
        f"{t('branch.client_name')}: {name}\n"
        f"{t('branch.client_phone')}: {phone}\n"
        f"{t('branch.client_text')}: {html.escape(message.text or '')}"
    )
    await message.bot.send_message(branch.admin_telegram_id, text, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t("branch.reply_button"), callback_data=ReplyCb(branch_id=branch.id, user_id=message.from_user.id).pack())]
    ]))
    await state.clear()
    await message.answer(t("branch.contact_sent"))


@router.callback_query(ReplyCb.filter())
async def start_admin_reply(callback: CallbackQuery, callback_data: ReplyCb, state: FSMContext, session: AsyncSession, t) -> None:
    branch = await session.get(Branch, callback_data.branch_id)
    authorized = callback.from_user.id in settings.admin_ids or (
        branch is not None and callback.from_user.id == branch.admin_telegram_id
    )
    if not authorized:
        await callback.answer(t("branch.reply_forbidden"), show_alert=True)
        return
    await state.set_state(AdminReply.waiting_text)
    await state.update_data(reply_user_id=callback_data.user_id)
    await callback.message.answer(t("branch.reply_request"))
    await callback.answer()


@router.message(AdminReply.waiting_text)
async def send_admin_reply(message: Message, state: FSMContext, session: AsyncSession, t) -> None:
    data = await state.get_data()
    user_id = int(data["reply_user_id"])
    await message.bot.send_message(user_id, t("branch.admin_reply_prefix") + "\n" + (message.text or ""))
    await state.clear()
    await message.answer(t("branch.reply_sent"))


@router.callback_query(MenuCb.filter(F.action == "back"))
async def back_to_menu(callback: CallbackQuery, session: AsyncSession, t) -> None:
    hot = await get_hot_slots(session, datetime.now(timezone.utc))
    await callback.message.edit_text(t("menu.title"), reply_markup=main_menu(t, show_hot=bool(hot)))
    await callback.answer()


@router.callback_query(MenuCb.filter(F.action == "contact_admin"))
async def contact_admin_menu(callback: CallbackQuery, session: AsyncSession, t) -> None:
    await list_branches(callback, session, t)