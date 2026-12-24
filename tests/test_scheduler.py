import asyncio
from unittest.mock import AsyncMock, patch

from app.scheduler import NotificationScheduler


async def test_tick_does_not_log_private_exception_details(db, caplog):
    bot = AsyncMock()
    scheduler = NotificationScheduler(db.sessions, bot)
    with patch('app.scheduler.NotificationPlanner.plan', new=AsyncMock(side_effect=RuntimeError('synthetic_secret'))):
        await scheduler.tick()
    assert 'Notification tick failed' in caplog.text and 'synthetic_secret' not in caplog.text
    bot.send_message.assert_not_called()
    assert not scheduler.tasks


async def test_scheduler_starts_and_stops_without_real_sends(db):
    bot = AsyncMock()
    scheduler = NotificationScheduler(db.sessions, bot)
    entered, cancelled = asyncio.Event(), asyncio.Event()
    async def tick():
        task = asyncio.current_task()
        scheduler.tasks.add(task)
        try:
            entered.set()
            await asyncio.Event().wait()
        finally:
            scheduler.tasks.discard(task)
            cancelled.set()
    scheduler.tick = tick
    scheduler.start()
    await asyncio.wait_for(entered.wait(), 5)
    await scheduler.close()
    assert cancelled.is_set() and not scheduler.tasks
    bot.send_message.assert_not_called()
