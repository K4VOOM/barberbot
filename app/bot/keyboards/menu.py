from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder
from aiogram.filters.callback_data import CallbackData


class MenuCb(CallbackData, prefix="menu"):
    action: str


class BranchCb(CallbackData, prefix="branch"):
    id: int
    action: str


class ServiceCb(CallbackData, prefix="service"):
    id: int
    action: str


class MasterCb(CallbackData, prefix="master"):
    id: int
    action: str


class SlotCb(CallbackData, prefix="slot"):
    id: int
    action: str


def language_keyboard(t) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text="Українська", callback_data=MenuCb(action="set_lang_uk").pack()),
        InlineKeyboardButton(text="English", callback_data=MenuCb(action="set_lang_en").pack()),
    )
    builder.row(InlineKeyboardButton(text=t("menu.back"), callback_data=MenuCb(action="back").pack()))
    return builder.as_markup()


def main_menu(t, show_hot: bool = False) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    items = [
        ("menu.booking", "booking"),
        ("menu.my_bookings", "my_bookings"),
        ("menu.branches", "branches"),
        ("menu.bonuses", "bonuses"),
        ("menu.status", "status"),
        ("menu.admin", "contact_admin"),
        ("menu.language", "language"),
    ]
    if show_hot:
        items.insert(0, ("menu.hot", "hot"))

    for lang_key, action in items:
        builder.row(InlineKeyboardButton(text=t(lang_key), callback_data=MenuCb(action=action).pack()))
    return builder.as_markup()