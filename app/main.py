import asyncio
import logging
from aiogram import Bot, Dispatcher
from aiogram.fsm.storage.memory import MemoryStorage, SimpleEventIsolation
from sqlalchemy import text
from app.config import Settings
from app.db import create_database
from app.handlers.access import build_router
from app.repositories.access import AccessRepository
from app.scheduler import NotificationScheduler

async def main():
    settings = Settings()
    if not settings.admin_telegram_ids or any(i <= 0 for i in settings.admin_telegram_ids):
        raise RuntimeError('Set positive ADMIN_TELEGRAM_IDS before startup')
    engine, sessions = create_database(settings.database_url)
    try:
        async with sessions.begin() as session:
            revision = await session.scalar(text('SELECT version_num FROM alembic_version'))
            if revision != '0007_excel':
                raise RuntimeError('Apply Alembic migrations before startup')
            await AccessRepository(session).bootstrap(settings.admin_telegram_ids)
        dispatcher = Dispatcher(storage=MemoryStorage(), events_isolation=SimpleEventIsolation())
        async with Bot(settings.bot_token.get_secret_value()) as bot:
            dispatcher.include_router(build_router(sessions, (await bot.get_me()).username))
            scheduler = NotificationScheduler(sessions, bot)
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
