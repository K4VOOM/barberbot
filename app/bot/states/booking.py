from aiogram.fsm.state import State, StatesGroup


class BookingFlow(StatesGroup):
    branch = State()
    service = State()
    master = State()
    date = State()
    time = State()
    confirm = State()

