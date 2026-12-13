from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from aiogram.fsm.context import FSMContext
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db.models import Branch, Booking, Master, MasterService, Service, User
from app.services.booking import change_status, create_guest_booking
from app.services.errors import InvalidTransition, SlotTakenError
from app.services.slots import get_slots_for_day
from app.services.stats import get_stats
from app.bot.keyboards.admin import AdminCb, AdminStatusCb, AdminPowerCb
from app.bot.keyboards.menu import MenuCb
from app.bot.states.admin import ManualBooking, PowerStatus
from app.bot.handlers.bonuses import BonusAdminCb

router = Router()
router.message.filter(F.from_user.id.in_(settings.admin_ids))
router.callback_query.filter(F.from_user.id.in_(settings.admin_ids))
TZ = ZoneInfo("Europe/Kyiv")


def menu_keyboard() -> InlineKeyboardMarkup:
    labels = {
        "bookings": "Записи", "manual": "Новий запис", "services": "Послуги",
        "masters": "Майстри", "schedule": "Розклад", "branches": "Філії",
        "power": "Статус світла", "hot": "Гарячі вікна", "bonuses": "Бонуси",
        "broadcast": "Розсилка", "stats": "Статистика",
    }
    rows = [[InlineKeyboardButton(text=text, callback_data=AdminCb(action=action).pack())]
            for action, text in labels.items()]
    return InlineKeyboardMarkup(inline_keyboard=rows)


@router.message(Command("admin"))
async def open_admin(message: Message) -> None:
    await message.answer("Панель адміністратора", reply_markup=menu_keyboard())


@router.callback_query(MenuCb.filter(F.action == "admin"))
async def open_admin_from_menu(callback: CallbackQuery) -> None:
    await callback.message.edit_text("Панель адміністратора", reply_markup=menu_keyboard())
    await callback.answer()


@router.callback_query(AdminCb.filter(F.action == "back"))
async def admin_back(callback: CallbackQuery) -> None:
    await callback.message.edit_text("Панель адміністратора", reply_markup=menu_keyboard())
    await callback.answer()


@router.callback_query(AdminCb.filter(F.action == "bookings") )
async def admin_bookings(callback: CallbackQuery, session: AsyncSession) -> None:
    today = datetime.now(TZ).date()
    tomorrow = today + timedelta(days=1)
    start = datetime.combine(today, datetime.min.time(), TZ).astimezone(timezone.utc)
    end = datetime.combine(tomorrow + timedelta(days=1), datetime.min.time(), TZ).astimezone(timezone.utc)
    result = await session.execute(
        select(Booking).where(Booking.starts_at >= start, Booking.starts_at < end,
                              Booking.status.in_(("new", "confirmed", "done", "no_show", "cancelled")))
        .order_by(Booking.starts_at)
    )
    rows = []
    for booking in result.scalars():
        master = await session.get(Master, booking.master_id)
        service = await session.get(Service, booking.service_id)
        local = booking.starts_at.astimezone(TZ)
        name = booking.guest_name
        if name is None and booking.user_id:
            user = await session.get(User, booking.user_id)
            name = user.name if user else "Гість"
        name = name or "Гість"
        text = f"{local.strftime('%H:%M')} · {name} · {master.name} · {service.name_uk}"
        rows.append([InlineKeyboardButton(text=text, callback_data=AdminCb(action="manage_booking", id=booking.id).pack())])
    rows.append([InlineKeyboardButton(text="Назад", callback_data=AdminCb(action="back").pack())])
    await callback.message.edit_text("Записи сьогодні та завтра", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await callback.answer()


@router.callback_query(AdminCb.filter(F.action == "manage_booking"))
async def manage_booking(callback: CallbackQuery, callback_data: AdminCb, session: AsyncSession) -> None:
    booking = await session.get(Booking, callback_data.id)
    if booking is None:
        await callback.answer("Запис не знайдено", show_alert=True)
        return
    rows = [
        [InlineKeyboardButton(text="Обслужено", callback_data=AdminStatusCb(booking_id=booking.id, status="done").pack())],
        [InlineKeyboardButton(text="Не прийшов", callback_data=AdminStatusCb(booking_id=booking.id, status="no_show").pack())],
        [InlineKeyboardButton(text="Скасувати", callback_data=AdminStatusCb(booking_id=booking.id, status="cancelled").pack())],
        [InlineKeyboardButton(text="Назад", callback_data=AdminCb(action="bookings").pack())],
    ]
    await callback.message.edit_text(f"Запис #{booking.id}: {booking.status}", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await callback.answer()


@router.callback_query(AdminStatusCb.filter())
async def set_booking_status(callback: CallbackQuery, callback_data: AdminStatusCb, session: AsyncSession) -> None:
    try:
        await change_status(session, callback_data.booking_id, callback_data.status)
        await session.commit()
        await callback.answer("Статус оновлено", show_alert=True)
        await admin_bookings(callback, session)
    except InvalidTransition as exc:
        await callback.answer(str(exc), show_alert=True)


@router.callback_query(AdminCb.filter(F.action == "power"))
async def power_list(callback: CallbackQuery, session: AsyncSession) -> None:
    result = await session.execute(select(Branch).where(Branch.is_active == True).order_by(Branch.id))
    rows = [[InlineKeyboardButton(text=b.name, callback_data=AdminCb(action="power_branch", id=b.id).pack())]
            for b in result.scalars()]
    rows.append([InlineKeyboardButton(text="Назад", callback_data=AdminCb(action="back").pack())])
    await callback.message.edit_text("Статус світла", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await callback.answer()


@router.callback_query(AdminCb.filter(F.action == "power_branch"))
async def power_branch(callback: CallbackQuery, callback_data: AdminCb, session: AsyncSession) -> None:
    branch = await session.get(Branch, callback_data.id)
    if branch is None:
        await callback.answer("Філію не знайдено", show_alert=True)
        return
    rows = [
        [InlineKeyboardButton(text="🟢 Світло", callback_data=AdminPowerCb(branch_id=branch.id, status="power").pack())],
        [InlineKeyboardButton(text="🟡 Генератор", callback_data=AdminPowerCb(branch_id=branch.id, status="generator").pack())],
        [InlineKeyboardButton(text="🔴 Не працюємо", callback_data=AdminPowerCb(branch_id=branch.id, status="off").pack())],
        [InlineKeyboardButton(text="Назад", callback_data=AdminCb(action="power").pack())],
    ]
    await callback.message.edit_text(f"{branch.name}: поточний статус {branch.power_status}", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await callback.answer()


@router.callback_query(AdminPowerCb.filter())
async def set_power(callback: CallbackQuery, callback_data: AdminPowerCb, session: AsyncSession, state: FSMContext) -> None:
    branch = await session.get(Branch, callback_data.branch_id)
    if branch is None:
        await callback.answer("Філію не знайдено", show_alert=True)
        await state.clear()
        return
    branch.power_status = callback_data.status
    branch.power_updated_at = datetime.now(timezone.utc)
    await session.commit()
    await state.update_data(power_branch_id=branch.id)
    await state.set_state(PowerStatus.note)
    await callback.message.edit_text("Додайте примітку статусу або надішліть -")
    await callback.answer()


@router.message(PowerStatus.note)
async def power_note(message: Message, state: FSMContext, session: AsyncSession) -> None:
    data = await state.get_data()
    branch = await session.get(Branch, int(data["power_branch_id"]))
    branch.power_note = None if message.text.strip() == "-" else message.text.strip()[:500]
    await session.commit()
    await state.clear()
    await message.answer("Статус оновлено", reply_markup=menu_keyboard())


@router.callback_query(AdminCb.filter(F.action == "manual"))
async def manual_start(callback: CallbackQuery, state: FSMContext, session: AsyncSession) -> None:
    await state.clear()
    result = await session.execute(select(Branch).where(Branch.is_active == True).order_by(Branch.id))
    rows = [[InlineKeyboardButton(text=b.name, callback_data=AdminCb(action="manual_branch", id=b.id).pack())]
            for b in result.scalars()]
    await state.set_state(ManualBooking.branch)
    await callback.message.edit_text("Обери філію", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await callback.answer()


@router.callback_query(ManualBooking.branch, AdminCb.filter(F.action == "manual_branch"))
async def manual_branch(callback: CallbackQuery, callback_data: AdminCb, state: FSMContext, session: AsyncSession) -> None:
    await state.update_data(branch_id=callback_data.id)
    result = await session.execute(select(Service).where(Service.is_active == True).order_by(Service.category, Service.name_uk))
    rows = [[InlineKeyboardButton(text=f"{s.name_uk} · {s.price} грн", callback_data=AdminCb(action="manual_service", id=s.id).pack())]
            for s in result.scalars()]
    await state.set_state(ManualBooking.service)
    await callback.message.edit_text("Обери послугу", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await callback.answer()


@router.callback_query(ManualBooking.service, AdminCb.filter(F.action == "manual_service"))
async def manual_service(callback: CallbackQuery, callback_data: AdminCb, state: FSMContext, session: AsyncSession) -> None:
    await state.update_data(service_id=callback_data.id)
    data = await state.get_data()
    result = await session.execute(select(Master).join(MasterService, MasterService.master_id == Master.id)
                                   .where(Master.branch_id == int(data["branch_id"]), Master.is_active == True,
                                          MasterService.service_id == callback_data.id).order_by(Master.name))
    rows = [[InlineKeyboardButton(text=m.name, callback_data=AdminCb(action="manual_master", id=m.id).pack())]
            for m in result.scalars()]
    await state.set_state(ManualBooking.master)
    await callback.message.edit_text("Обери майстра", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await callback.answer()


@router.callback_query(ManualBooking.master, AdminCb.filter(F.action == "manual_master"))
async def manual_master(callback: CallbackQuery, callback_data: AdminCb, state: FSMContext) -> None:
    await state.update_data(master_id=callback_data.id)
    await state.set_state(ManualBooking.date)
    today = datetime.now(TZ).date()
    rows = [[InlineKeyboardButton(text=(today + timedelta(days=i)).strftime("%d.%m"), callback_data=AdminCb(action="manual_date", id=i).pack())]
            for i in range(14)]
    rows = [rows[i:i+7] for i in range(0, len(rows), 7)]
    await callback.message.edit_text("Обери дату", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await callback.answer()


@router.callback_query(ManualBooking.date, AdminCb.filter(F.action == "manual_date"))
async def manual_date(callback: CallbackQuery, callback_data: AdminCb, state: FSMContext, session: AsyncSession) -> None:
    day = datetime.now(TZ).date() + timedelta(days=callback_data.id)
    data = await state.get_data()
    slots = await get_slots_for_day(session, int(data["master_id"]), int(data["service_id"]), day)
    rows = [[InlineKeyboardButton(text=s.astimezone(TZ).strftime("%H:%M"), callback_data=AdminCb(action="manual_time", id=i).pack())]
            for i, s in enumerate(slots)]
    slot_values = [s.astimezone(timezone.utc).isoformat() for s in slots]
    await state.update_data(manual_slots=slot_values)
    rows = [rows[i:i+4] for i in range(0, len(rows), 4)]
    await state.update_data(manual_day=day.isoformat())
    await state.set_state(ManualBooking.time)
    await callback.message.edit_text("Обери час", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await callback.answer()


@router.callback_query(ManualBooking.time, AdminCb.filter(F.action == "manual_time"))
async def manual_time(callback: CallbackQuery, callback_data: AdminCb, state: FSMContext) -> None:
    data = await state.get_data()
    slots = data.get("manual_slots", [])
    if callback_data.id < 0 or callback_data.id >= len(slots):
        await callback.answer("Час застарів, почніть заново", show_alert=True)
        await state.clear()
        return
    await state.update_data(manual_slot=slots[callback_data.id])
    await state.set_state(ManualBooking.name)
    await callback.message.edit_text("Введи імʼя гостя")
    await callback.answer()


@router.message(ManualBooking.name)
async def manual_name(message: Message, state: FSMContext) -> None:
    await state.update_data(guest_name=message.text.strip()[:100])
    await state.set_state(ManualBooking.phone)
    await message.answer("Введи телефон гостя")


@router.message(ManualBooking.phone)
async def manual_phone(message: Message, state: FSMContext, session: AsyncSession) -> None:
    data = await state.get_data()
    if not data.get("manual_slot"):
        await state.clear()
        await message.answer("Час застарів, почніть заново", reply_markup=menu_keyboard())
        return
    starts = datetime.fromisoformat(data["manual_slot"])
    try:
        booking = await create_guest_booking(session, int(data["master_id"]), int(data["service_id"]), starts,
                                             data["guest_name"], message.text.strip())
        await session.commit()
        await state.clear()
        await message.answer(f"Гостьовий запис створено #{booking.id}", reply_markup=menu_keyboard())
    except (SlotTakenError, ValueError):
        await session.rollback()
        await state.clear()
        await message.answer("Цей час недоступний або дані некоректні", reply_markup=menu_keyboard())


@router.callback_query(AdminCb.filter(F.action.in_({"schedule", "branches", "hot", "broadcast"})))
async def admin_placeholders(callback: CallbackQuery, callback_data: AdminCb) -> None:
    await callback.answer("Розділ доступний у наступному кроці налаштування", show_alert=True)


@router.callback_query(AdminCb.filter(F.action == "stats") )
async def admin_stats(callback: CallbackQuery, session: AsyncSession) -> None:
    stats = await get_stats(session, "week")
    text = ("Статистика за тиждень\n"
            f"Записи: {stats['statuses']}\nВиручка: {stats['revenue']} грн\n"
            f"No-show: {stats['no_show_percent']}%\nСередній рейтинг: {stats['average_rating']}\n"
            f"Нових клієнтів: {stats['new_clients']}\n"
            "Топ майстри: " + ", ".join(f"{name} ({count})" for name, count in stats["top_masters"]))
    await callback.message.edit_text(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=[
        [__import__("aiogram").types.InlineKeyboardButton(text="Назад", callback_data=AdminCb(action="back").pack())]
    ]))
    await callback.answer()


@router.callback_query(AdminCb.filter(F.action == "services"))
async def admin_services(callback: CallbackQuery, session: AsyncSession) -> None:
    result = await session.execute(select(Service).order_by(Service.category, Service.name_uk))
    rows = [[InlineKeyboardButton(text=f"{'🟢' if s.is_active else '🔴'} {s.name_uk} · {s.price} грн · {s.duration_min} хв", callback_data=AdminCb(action="toggle_service", id=s.id).pack())] for s in result.scalars()]
    rows.append([InlineKeyboardButton(text="Назад", callback_data=AdminCb(action="back").pack())])
    await callback.message.edit_text("Послуги", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await callback.answer()


@router.callback_query(AdminCb.filter(F.action == "toggle_service"))
async def toggle_service(callback: CallbackQuery, callback_data: AdminCb, session: AsyncSession) -> None:
    service = await session.get(Service, callback_data.id)
    if service:
        service.is_active = not service.is_active
        await session.commit()
    await admin_services(callback, session)


@router.callback_query(AdminCb.filter(F.action == "masters"))
async def admin_masters(callback: CallbackQuery, session: AsyncSession) -> None:
    result = await session.execute(select(Master).order_by(Master.name))
    rows = [[InlineKeyboardButton(text=f"{'🟢' if m.is_active else '🔴'} {m.name}", callback_data=AdminCb(action="toggle_master", id=m.id).pack())] for m in result.scalars()]
    rows.append([InlineKeyboardButton(text="Назад", callback_data=AdminCb(action="back").pack())])
    await callback.message.edit_text("Майстри", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await callback.answer()


@router.callback_query(AdminCb.filter(F.action == "toggle_master"))
async def toggle_master(callback: CallbackQuery, callback_data: AdminCb, session: AsyncSession) -> None:
    master = await session.get(Master, callback_data.id)
    if master:
        result = await session.execute(select(Booking).where(Booking.master_id == master.id, Booking.status.in_(("new", "confirmed")), Booking.starts_at >= func.now()))
        future = list(result.scalars())
        if future and master.is_active:
            await callback.answer(f"У майстра є майбутні записи: {len(future)}", show_alert=True)
            return
        master.is_active = not master.is_active
        await session.commit()
    await admin_masters(callback, session)

