import asyncio
import logging
from aiogram import Bot, Dispatcher, Router, F
from aiogram.filters import CommandStart
from aiogram.types import Message
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from app.config import Settings

async def main():
    settings = Settings()
    if not settings.admin_telegram_ids:
        raise RuntimeError('Set ADMIN_TELEGRAM_IDS before startup')
    engine = create_async_engine(settings.database_url)
    try:
        async with engine.connect() as conn:
            await conn.execute(text('SELECT 1'))
    finally:
        await engine.dispose()
    router = Router()

    @router.message(CommandStart(), F.chat.type == 'private')
    async def start(message: Message):
        if message.from_user is None or message.from_user.id not in settings.admin_telegram_ids:
            await message.answer('Доступ запрещён.')
            return
        await message.answer('🎂 Birthday Bot\nСтартовая версия. Подключение к базе данных проверено. Модули сотрудников и уведомлений пока не реализованы.')

    dispatcher = Dispatcher()
    dispatcher.include_router(router)
    async with Bot(settings.bot_token.get_secret_value()) as bot:
        await dispatcher.start_polling(bot, allowed_updates=dispatcher.resolve_used_update_types())

if __name__ == '__main__':
    logging.basicConfig(level=logging.INFO)
    asyncio.run(main())
