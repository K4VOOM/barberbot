from aiogram.fsm.state import State, StatesGroup


class ManualBooking(StatesGroup):
    branch = State()
    service = State()
    master = State()
    date = State()
    time = State()
    name = State()
    phone = State()


class PowerStatus(StatesGroup):
    note = State()


class ServiceEdit(StatesGroup):
    choose = State()
    price = State()
    duration = State()


class MasterEdit(StatesGroup):
    name = State()
    specialization = State()
    telegram_id = State()


class DayOffEdit(StatesGroup):
    date = State()
    reason = State()

