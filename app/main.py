import asyncio
import logging
from aiogram import Bot, Dispatcher
from aiogram.fsm.storage.memory import MemoryStorage, SimpleEventIsolation
from sqlalchemy import text
from app.config import Settings
from app.db import SCHEMA_REVISION, create_database
from app.handlers.access import build_router
from app.repositories.access import AccessRepository
from app.scheduler import NotificationScheduler

async def main():
    settings = Settings()
    if not settings.admin_telegram_ids or any(i <= 0 for i in settings.admin_telegram_ids):
        raise RuntimeError('Set positive ADMIN_TELEGRAM_IDS before startup')
    engine, sessions = create_database(settings.database_url, audit_source="bot")
    try:
        async with sessions.begin() as session:
            revision = await session.scalar(text('SELECT version_num FROM alembic_version'))
            if revision != SCHEMA_REVISION:
                raise RuntimeError('Apply Alembic migrations before startup')
            await AccessRepository(session).bootstrap(settings.admin_telegram_ids)
            from app.repositories.notifications import NotificationRepository
            await NotificationRepository(session).suppress_forbidden()
        dispatcher = Dispatcher(storage=MemoryStorage(), events_isolation=SimpleEventIsolation())
        from app.instance import bot_instance
        from aiogram.utils.token import extract_bot_id
        async with bot_instance(engine, extract_bot_id(settings.bot_token.get_secret_value())), Bot(settings.bot_token.get_secret_value()) as bot:
            from app.miniapp import configure_menu, launch_url
            await configure_menu(bot, settings)
            dispatcher.include_router(build_router(sessions, (await bot.get_me()).username, launch_url(settings)))
            scheduler = NotificationScheduler(sessions, bot, launch_url(settings))
            scheduler.start()
            try:
                await dispatcher.start_polling(bot, allowed_updates=dispatcher.resolve_used_update_types(),
                                               close_bot_session=False)
            finally:
                await scheduler.close()
    finally:
        await engine.dispose()

if __name__ == '__main__':
    logging.basicConfig(level=logging.INFO)
    asyncio.run(main())
