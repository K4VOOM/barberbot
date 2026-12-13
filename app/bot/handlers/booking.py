from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from aiogram import F, Router
from aiogram.filters.callback_data import CallbackData
from aiogram.fsm.context import FSMContext
from aiogram.types import BufferedInputFile, CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup
from sqlalchemy import select, func, and_
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.keyboards.menu import MenuCb, main_menu
from app.bot.states.booking import BookingFlow
from app.db.models import Branch, Booking, Master, MasterService, Service, User
from app.services.booking import cancel_booking, create_booking, get_active_booking_count, transfer_booking
from app.services.bonuses import spend
from app.services.errors import InvalidTransition, SlotTakenError
from app.services.slots import get_slots_for_day

router = Router()
TZ = ZoneInfo("Europe/Kyiv")


class BranchPick(CallbackData, prefix="bp"):
    id: int


class ServicePick(CallbackData, prefix="sp"):
    id: int
    value: str = ""


class MasterPick(CallbackData, prefix="mp"):
    id: int


class DatePick(CallbackData, prefix="dp"):
    value: str


class SlotPick(CallbackData, prefix="tp"):
    value: str


class ConfirmCb(CallbackData, prefix="confirm"):
    action: str


class BookingManageCb(CallbackData, prefix="bm"):
    action: str
    id: int


def nav_keyboard(t, back_action: str = "booking_cancel") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t("menu.back"), callback_data=BookingManageCb(action=back_action, id=0).pack())],
        [InlineKeyboardButton(text=t("menu.cancel"), callback_data=BookingManageCb(action="cancel_flow", id=0).pack())],
    ])


async def start_booking(callback: CallbackQuery, state: FSMContext, session: AsyncSession, user: User | None, t) -> None:
    await state.clear()
    if user is None:
        await state.clear()
        await callback.answer(t("booking.login_required"), show_alert=True)
        return
    if await get_active_booking_count(session, user.id) >= 3:
        await callback.answer(t("booking.max_active"), show_alert=True)
        return

    result = await session.execute(select(Branch).where(Branch.is_active == True).order_by(Branch.id))
    branches = list(result.scalars())
    if len(branches) == 1:
        await state.update_data(branch_id=branches[0].id)
        await show_categories(callback, state, session, t, branches[0].id)
        return

    rows = [[InlineKeyboardButton(text=b.name, callback_data=BranchPick(id=b.id).pack())] for b in branches]
    rows.append([InlineKeyboardButton(text=t("menu.cancel"), callback_data=BookingManageCb(action="cancel_flow", id=0).pack())])
    await state.set_state(BookingFlow.branch)
    await callback.message.edit_text(t("booking.choose_branch"), reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await callback.answer()


@router.callback_query(MenuCb.filter(F.action == "booking"))
async def booking_menu(callback: CallbackQuery, state: FSMContext, session: AsyncSession, user: User | None, t) -> None:
    await start_booking(callback, state, session, user, t)


@router.callback_query(BranchPick.filter())
async def pick_branch(callback: CallbackQuery, callback_data: BranchPick, state: FSMContext, session: AsyncSession, t) -> None:
    await state.update_data(branch_id=callback_data.id)
    await show_categories(callback, state, session, t, callback_data.id)


async def show_categories(callback: CallbackQuery, state: FSMContext, session: AsyncSession, t, branch_id: int) -> None:
    result = await session.execute(
        select(Service.category).join(MasterService, MasterService.service_id == Service.id)
        .join(Master, and_(Master.id == MasterService.master_id, Master.branch_id == branch_id))
        .where(Service.is_active == True, Master.is_active == True)
        .distinct().order_by(Service.category)
    )
    categories = list(result.scalars())
    rows = []
    for category in categories:
        callback_data = ServicePick(id=0, value=category)
        rows.append([InlineKeyboardButton(text=t("booking.category." + category), callback_data=callback_data.pack())])

    rows.append([InlineKeyboardButton(text=t("menu.cancel"), callback_data=BookingManageCb(action="cancel_flow", id=0).pack())])
    await state.set_state(BookingFlow.service)
    await callback.message.edit_text(t("booking.choose_category"), reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await callback.answer()


@router.callback_query(ServicePick.filter(F.id == 0))
async def pick_category(callback: CallbackQuery, callback_data: ServicePick, state: FSMContext, session: AsyncSession, t) -> None:
    data = await state.get_data()
    branch_id = int(data["branch_id"])
    result = await session.execute(
        select(Service).join(MasterService, MasterService.service_id == Service.id)
        .join(Master, and_(Master.id == MasterService.master_id, Master.branch_id == branch_id))
        .where(Service.category == callback_data.value, Service.is_active == True, Master.is_active == True)
        .distinct().order_by(Service.name_uk)
    )
    services = list(result.scalars())
    rows = [[InlineKeyboardButton(text=f"{s.name_uk} — {s.price} грн · {s.duration_min} хв", callback_data=ServicePick(id=s.id).pack())] for s in services]
    rows.append([InlineKeyboardButton(text=t("menu.back"), callback_data=BookingManageCb(action="start_over", id=0).pack())])
    await callback.message.edit_text(t("booking.choose_service"), reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await callback.answer()


@router.callback_query(ServicePick.filter(F.id > 0))
async def pick_service(callback: CallbackQuery, callback_data: ServicePick, state: FSMContext, session: AsyncSession, t) -> None:
    await state.update_data(service_id=callback_data.id)
    data = await state.get_data()
    branch_id = int(data["branch_id"])

    result = await session.execute(
        select(Master).join(MasterService, MasterService.master_id == Master.id)
        .where(Master.branch_id == branch_id, Master.is_active == True, MasterService.service_id == callback_data.id)
        .order_by(Master.rating.desc(), Master.name)
    )
    masters = list(result.scalars())
    rows = [[InlineKeyboardButton(text=f"{m.name} ⭐ {m.rating:.1f} · {m.specialization}", callback_data=MasterPick(id=m.id).pack())] for m in masters]
    rows.append([InlineKeyboardButton(text=t("booking.any_master"), callback_data=MasterPick(id=0).pack())])
    rows.append([InlineKeyboardButton(text=t("menu.cancel"), callback_data=BookingManageCb(action="cancel_flow", id=0).pack())])
    await state.set_state(BookingFlow.master)
    await callback.message.edit_text(t("booking.choose_master"), reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await callback.answer()


@router.callback_query(MasterPick.filter())
async def pick_master(callback: CallbackQuery, callback_data: MasterPick, state: FSMContext, session: AsyncSession, t) -> None:
    data = await state.get_data()
    if callback_data.id == 0:
        service_id = int(data["service_id"])
        branch_id = int(data["branch_id"])
        masters = await session.execute(select(Master.id).join(MasterService, MasterService.master_id == Master.id).where(Master.branch_id == branch_id, MasterService.service_id == service_id, Master.is_active == True))
        today = datetime.now(TZ).date()
        chosen = None
        for master_id in masters.scalars():
            for offset in range(14):
                day = today + timedelta(days=offset)
                slots = await get_slots_for_day(session, master_id, service_id, day)
                if slots:
                    chosen = master_id
                    break
            if chosen:
                break
        if chosen is None:
            await callback.answer(t("booking.no_slots"), show_alert=True)
            return
        master_id = chosen
    else:
        master_id = callback_data.id

    await state.update_data(master_id=master_id)
    await show_dates(callback, state, session, t)


async def show_dates(callback: CallbackQuery, state: FSMContext, session: AsyncSession, t) -> None:
    data = await state.get_data()
    master_id = int(data["master_id"])
    service_id = int(data["service_id"])
    today = datetime.now(TZ).date()
    rows: list[list[InlineKeyboardButton]] = []
    row: list[InlineKeyboardButton] = []
    for offset in range(14):
        day = today + timedelta(days=offset)
        slots = await get_slots_for_day(session, master_id, service_id, day)
        text = day.strftime("%d.%m") if slots else "·"
        callback_data = DatePick(value=day.isoformat()).pack() if slots else "inactive"
        row.append(InlineKeyboardButton(text=text, callback_data=callback_data))
        if len(row) == 7:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([InlineKeyboardButton(text=t("menu.cancel"), callback_data=BookingManageCb(action="cancel_flow", id=0).pack())])
    await state.set_state(BookingFlow.date)
    await callback.message.edit_text(t("booking.choose_date"), reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await callback.answer()


@router.callback_query(DatePick.filter())
async def pick_date(callback: CallbackQuery, callback_data: DatePick, state: FSMContext, session: AsyncSession, t) -> None:
    await state.update_data(day=callback_data.value)
    data = await state.get_data()
    day = date.fromisoformat(callback_data.value)
    slots = await get_slots_for_day(session, int(data["master_id"]), int(data["service_id"]), day)
    rows: list[list[InlineKeyboardButton]] = []
    row: list[InlineKeyboardButton] = []
    for slot in slots:
        local = slot.astimezone(TZ)
        row.append(InlineKeyboardButton(text=local.strftime("%H:%M"), callback_data=SlotPick(value=slot.strftime("%Y%m%dT%H%M%SZ")).pack()))
        if len(row) == 4:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([InlineKeyboardButton(text=t("menu.cancel"), callback_data=BookingManageCb(action="cancel_flow", id=0).pack())])
    await state.set_state(BookingFlow.time)
    await callback.message.edit_text(t("booking.choose_time"), reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await callback.answer()


@router.callback_query(SlotPick.filter())
async def pick_slot(callback: CallbackQuery, callback_data: SlotPick, state: FSMContext, session: AsyncSession, t) -> None:
    await state.update_data(starts_at=callback_data.value)
    data = await state.get_data()
    branch = await session.get(Branch, int(data["branch_id"]))
    service = await session.get(Service, int(data["service_id"]))
    master = await session.get(Master, int(data["master_id"]))
    if branch is None or service is None or master is None:
        await state.clear()
        await callback.answer(t("booking.session_expired"), show_alert=True)
        return

    local = parse_slot(callback_data.value).astimezone(TZ)
    text = (f"{t('booking.summary')}\n{t('branch.address')}: {branch.address}\n"
            f"{t('booking.service')}: {service.name_uk}\n{t('booking.master')}: {master.name}\n"
            f"{t('booking.date')}: {local.strftime('%d.%m.%Y %H:%M')}\n"
            f"{t('booking.price')}: {service.price} грн")
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t("booking.confirm"), callback_data=ConfirmCb(action="yes").pack())],
        [InlineKeyboardButton(text=t("booking.use_bonuses"), callback_data=ConfirmCb(action="bonus").pack())],
        [InlineKeyboardButton(text=t("menu.cancel"), callback_data=ConfirmCb(action="no").pack())],
    ])
    await state.set_state(BookingFlow.confirm)
    await callback.message.edit_text(text, reply_markup=keyboard)
    await callback.answer()


@router.callback_query(ConfirmCb.filter(F.action == "yes"))
async def confirm_booking(callback: CallbackQuery, state: FSMContext, session: AsyncSession, user: User | None, t) -> None:
    if user is None:
        await state.clear()
        await callback.answer(t("booking.login_required"), show_alert=True)
        return

    data = await state.get_data()
    if not data or not all(k in data for k in ("master_id", "service_id", "starts_at")):
        await state.clear()
        await callback.answer(t("booking.session_expired"), show_alert=True)
        await callback.message.edit_text(t("booking.session_expired"), reply_markup=main_menu(t, False))
        return
    try:
        starts = parse_slot(data["starts_at"])
        transfer_id = data.get("transfer_id")
        if transfer_id:
            old, booking = await transfer_booking(session, int(transfer_id), user.id, int(data["master_id"]), int(data["service_id"]), starts)
        else:
            booking = await create_booking(session, user.id, int(data["master_id"]), int(data["service_id"]), starts)
        if data.get("use_bonuses"):
            amount = min(user.bonus_balance, (booking.price - booking.discount) // 2)
            await spend(session, user, booking, amount)
        await session.commit()
    except SlotTakenError:
        await session.rollback()
        await callback.answer(t("booking.slot_taken"), show_alert=True)
        await state.set_state(BookingFlow.date)
        await show_dates(callback, state, session, t)
        return
    except InvalidTransition:
        await session.rollback()
        await state.clear()
        await callback.answer(t("booking.session_expired"), show_alert=True)
        return

    await state.clear()
    master = await session.get(Master, booking.master_id)
    branch = await session.get(Branch, booking.branch_id)
    service = await session.get(Service, booking.service_id)
    local = booking.starts_at.astimezone(TZ)
    text = f"{t('booking.confirmed')}\n{branch.name}\n{service.name_uk}\n{master.name}\n{local.strftime('%d.%m.%Y %H:%M')}"

    utc_start = booking.starts_at.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    utc_end = booking.ends_at.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    ics = ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//BarberBot//Booking//EN\r\nBEGIN:VEVENT\r\n"
           f"UID:booking-{booking.id}@barberbot\r\nDTSTART:{utc_start}\r\nDTEND:{utc_end}\r\n"
           f"SUMMARY:{service.name_uk}\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t("booking.my_bookings"), callback_data=MenuCb(action="my_bookings").pack())]
    ])
    await callback.message.edit_text(text, reply_markup=keyboard)
    await callback.message.answer_document(BufferedInputFile(ics.encode(), filename="booking.ics"))

    if master.telegram_id:
        await callback.bot.send_message(master.telegram_id, f"Новий запис: {user.name}, {service.name_uk}, {local.strftime('%d.%m.%Y %H:%M')}")
    if branch.admin_telegram_id:
        await callback.bot.send_message(branch.admin_telegram_id, f"Новий запис: {user.name}, {master.name}, {service.name_uk}, {local.strftime('%d.%m.%Y %H:%M')}")


@router.callback_query(ConfirmCb.filter(F.action == "bonus"))
async def toggle_bonuses(callback: CallbackQuery, state: FSMContext, user: User | None, t) -> None:
    data = await state.get_data()
    enabled = not bool(data.get("use_bonuses", False))
    await state.update_data(use_bonuses=enabled)
    await callback.answer(("Бонуси застосовано" if enabled else "Списання бонусів вимкнено"), show_alert=True)


@router.callback_query(BookingManageCb.filter(F.action == "cancel_flow"))
@router.callback_query(ConfirmCb.filter(F.action == "no"))
async def cancel_flow(callback: CallbackQuery, state: FSMContext, t) -> None:
    await state.clear()
    await callback.message.edit_text(t("menu.title"), reply_markup=main_menu(t, False))
    await callback.answer()


@router.callback_query(MenuCb.filter(F.action == "my_bookings"))
async def my_bookings(callback: CallbackQuery, session: AsyncSession, user: User | None, t) -> None:
    if user is None:
        await callback.answer(t("booking.login_required"), show_alert=True)
        return
    result = await session.execute(select(Booking).where(Booking.user_id == user.id, Booking.status.in_(("new", "confirmed")), Booking.starts_at >= func.now()).order_by(Booking.starts_at))
    bookings = list(result.scalars())
    if not bookings:
        await callback.message.edit_text(t("booking.none"), reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=t("menu.back"), callback_data=MenuCb(action="back").pack())]]))
        await callback.answer()
        return
    rows = []
    for booking in bookings:
        master = await session.get(Master, booking.master_id)
        service = await session.get(Service, booking.service_id)
        local = booking.starts_at.astimezone(TZ)
        text = f"{service.name_uk} · {master.name} · {local.strftime('%d.%m %H:%M')}"
        rows.append([InlineKeyboardButton(text=text, callback_data=BookingManageCb(action="manage", id=booking.id).pack())])
    rows.append([InlineKeyboardButton(text=t("menu.back"), callback_data=MenuCb(action="back").pack())])
    await callback.message.edit_text(t("booking.my_bookings_title"), reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await callback.answer()


@router.callback_query(BookingManageCb.filter(F.action == "manage"))
async def manage_booking(callback: CallbackQuery, callback_data: BookingManageCb, session: AsyncSession, user: User | None, t) -> None:
    booking = await session.get(Booking, callback_data.id)
    if booking is None or user is None or booking.user_id != user.id:
        await callback.answer(t("booking.session_expired"), show_alert=True)
        return
    master = await session.get(Master, booking.master_id)
    service = await session.get(Service, booking.service_id)
    local = booking.starts_at.astimezone(TZ)
    text = f"{service.name_uk}\n{master.name}\n{local.strftime('%d.%m.%Y %H:%M')}"
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t("menu.cancel"), callback_data=BookingManageCb(action="cancel", id=booking.id).pack())],
        [InlineKeyboardButton(text=t("booking.transfer"), callback_data=BookingManageCb(action="transfer", id=booking.id).pack())],
        [InlineKeyboardButton(text=t("menu.back"), callback_data=MenuCb(action="my_bookings").pack())],
    ])
    await callback.message.edit_text(text, reply_markup=keyboard)
    await callback.answer()


@router.callback_query(BookingManageCb.filter(F.action == "cancel"))
async def cancel_booking_handler(callback: CallbackQuery, callback_data: BookingManageCb, session: AsyncSession, user: User | None, t) -> None:
    try:
        await cancel_booking(session, callback_data.id, datetime.now(timezone.utc), user.id if user else None)
        await session.commit()
        await callback.answer(t("booking.cancelled"), show_alert=True)
        await my_bookings(callback, session, user, t)
    except InvalidTransition:
        await callback.answer(t("booking.cancel_admin"), show_alert=True)


@router.callback_query(BookingManageCb.filter(F.action == "transfer"))
async def transfer_booking_handler(callback: CallbackQuery, callback_data: BookingManageCb, state: FSMContext, session: AsyncSession, user: User | None, t) -> None:
    booking = await session.get(Booking, callback_data.id)
    if booking is None or user is None or booking.user_id != user.id:
        await callback.answer(t("booking.session_expired"), show_alert=True)
        return
    await state.clear()
    await state.update_data(transfer_id=booking.id, branch_id=booking.branch_id, service_id=booking.service_id, master_id=booking.master_id)
    await state.set_state(BookingFlow.date)
    await callback.message.edit_text(t("booking.choose_date"))
    await show_dates(callback, state, session, t)


def parse_slot(value: str) -> datetime:
    return datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)


@router.callback_query(F.data == "inactive")
async def inactive_date(callback: CallbackQuery, t) -> None:
    await callback.answer(t("booking.no_slots"), show_alert=True)
