"""One poller/scheduler per Telegram bot and PostgreSQL database."""
from contextlib import asynccontextmanager
from sqlalchemy import text


@asynccontextmanager
async def bot_instance(engine, bot_id):
    # Separate namespace from transaction-scoped business locks; no token is persisted.
    async with engine.connect() as connection:
        key = int(bot_id) ^ 0x4269727468646179
        acquired = await connection.scalar(text('SELECT pg_try_advisory_lock(:key)'), {'key': key})
        await connection.commit()
        if not acquired:
            raise RuntimeError('Another bot instance already owns this database')
        try:
            yield
        finally:
            await connection.execute(text('SELECT pg_advisory_unlock(:key)'), {'key': key})
            await connection.commit()
