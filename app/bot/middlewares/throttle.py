import time
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject, Message


class ThrottleMiddleware(BaseMiddleware):
    def __init__(self, seconds: float = 20.0) -> None:
        self.seconds = seconds
        self.last_sent: dict[int, float] = {}

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        if isinstance(event, Message) and event.from_user:
            state = data.get("state")
            raw_state = await state.get_state() if state is not None else None
            if raw_state and raw_state.endswith("ContactAdmin:waiting_text"):
                now = time.monotonic()
                user_id = event.from_user.id
                last = self.last_sent.get(user_id)
                if last is not None and now - last < self.seconds:
                    data["throttled"] = True
                    return await handler(event, data)
                self.last_sent[user_id] = now
        data["throttled"] = False
        return await handler(event, data)

