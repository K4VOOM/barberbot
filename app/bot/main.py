import asyncio

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage

from app.bot.middlewares.db import DbSessionMiddleware
from app.bot.middlewares.i18n import I18nMiddleware
from app.db.session import async_session
from app.config import settings
from app.i18n import Translator
from app.logging_setup import setup_logging, on_error

from app.bot.handlers.common import router as common_router
from app.bot.handlers.branches import router as branches_router
from app.bot.handlers.booking import router as booking_router
from app.bot.handlers.admin import router as admin_router
from app.bot.handlers.master import router as master_router
from app.bot.middlewares.throttle import ThrottleMiddleware
from app.bot.handlers.schedule_actions import router as schedule_actions_router
from app.bot.handlers.bonuses import router as bonuses_router
from app.bot.scheduler import build_scheduler

setup_logging()


async def main() -> None:
    bot = Bot(token=settings.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))

    translator = Translator()
    dp = Dispatcher(storage=MemoryStorage())
    dp.include_router(common_router)
    dp.include_router(branches_router)
    dp.include_router(booking_router)
    dp.include_router(admin_router)
    dp.include_router(master_router)
    dp.include_router(schedule_actions_router)
    dp.include_router(bonuses_router)
    dp.update.outer_middleware(DbSessionMiddleware(session_pool=async_session))
    dp.update.outer_middleware(I18nMiddleware(translator))
    dp.update.outer_middleware(ThrottleMiddleware())

    scheduler = build_scheduler(bot)
    scheduler.start()

    dp.errors.register(on_error)

    await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())


if __name__ == "__main__":
    asyncio.run(main())