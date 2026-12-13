from aiogram.filters.callback_data import CallbackData


class AdminCb(CallbackData, prefix="admin"):
    action: str
    id: int = 0


class AdminStatusCb(CallbackData, prefix="astatus"):
    booking_id: int
    status: str


class AdminPowerCb(CallbackData, prefix="apower"):
    branch_id: int
    status: str

