from aiogram.filters.callback_data import CallbackData
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup


class BookingCb(CallbackData, prefix="booking"):
    action: str
    id: int = 0
    value: str = ""


def buttons(rows: list[list[InlineKeyboardButton]], cancel: bool = True) -> InlineKeyboardMarkup:
    if cancel:
        rows.append([InlineKeyboardButton(text="Скасувати", callback_data=BookingCb(action="cancel").pack())])
    return InlineKeyboardMarkup(inline_keyboard=rows)

