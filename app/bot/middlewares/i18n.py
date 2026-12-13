from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject, User as TelegramUser
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import User
from app.i18n import Translator


class I18nMiddleware(BaseMiddleware):
    def __init__(self, translator: Translator) -> None:
        self.translator = translator

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        tg_user: TelegramUser | None = data.get("event_from_user")
        lang = "uk"
        user: User | None = None

        session: AsyncSession | None = data.get("session")
        if tg_user is not None and session is not None:
            result = await session.execute(select(User).where(User.telegram_id == tg_user.id))
            user = result.scalar_one_or_none()
            if user is not None:
                lang = user.language
            elif tg_user.language_code:
                lang = "en" if tg_user.language_code.lower().startswith("en") else "uk"

        def t(key: str, **params: Any) -> str:
            return self.translator.t(lang, key, **params)

        data["user"] = user
        data["lang"] = lang
        data["t"] = t
        return await handler(event, data)

