import asyncio
import logging
from datetime import datetime, timezone

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from app.services.notifications import NotificationPlanner, NotificationWorker


class NotificationScheduler:
    def __init__(self, sessions, bot, miniapp_url=None):
        self.miniapp_url = miniapp_url
        self.sessions = sessions
        self.bot = bot
        self.scheduler = AsyncIOScheduler(timezone='UTC')
        self.tasks = set()

    async def send(self, chat_id, text, reply_markup=None):
        if self.miniapp_url:
            from app.miniapp import notification_keyboard
            reply_markup = notification_keyboard(reply_markup, self.miniapp_url)
        message = await self.bot.send_message(chat_id, text, reply_markup=reply_markup)
        return message.message_id

    async def tick(self):
        task = asyncio.current_task()
        self.tasks.add(task)
        try:
            async with self.sessions.begin() as session:
                session.info["audit_source"]="system"
                await NotificationPlanner(session).plan()
            worker = NotificationWorker(self.sessions, self.send)
            for _ in range(100):
                if not await worker.run_one():
                    break
            from app.services.file_delivery import FileDeliveryWorker
            async def document(chat,data,name):
                from aiogram.types import BufferedInputFile
                await self.bot.send_document(chat,BufferedInputFile(data,filename=name))
            files=FileDeliveryWorker(self.sessions,document)
            for _ in range(5):
                if not await files.run_one():break
        except asyncio.CancelledError:
            raise
        except Exception:
            # Do not let APScheduler print exceptions with DB/API parameters.
            logging.getLogger(__name__).error('Notification tick failed; durable jobs will be retried')
        finally:
            self.tasks.discard(task)

    async def broadcast_tick(self):
        # A separate, bounded manual queue: no changes to birthday reminder recipients.
        task = asyncio.current_task()
        self.tasks.add(task)
        try:
            from aiogram.types import LinkPreviewOptions
            from app.services.broadcasts import BroadcastWorker
            async def send_private(chat, text):
                await self.bot.send_message(chat, text, parse_mode=None,
                    link_preview_options=LinkPreviewOptions(is_disabled=True))
            worker = BroadcastWorker(self.sessions, send_private)
            for _ in range(10):
                if not await worker.run_one():
                    break
                await asyncio.sleep(.2)
        except asyncio.CancelledError:
            raise
        except Exception:
            logging.getLogger(__name__).error('Manual broadcast tick failed; attempted deliveries will not be retried')
        finally:
            self.tasks.discard(task)

    def start(self):
        self.scheduler.add_job(self.tick, 'interval', seconds=30, max_instances=1,
                               coalesce=True, misfire_grace_time=60,
                               next_run_time=datetime.now(timezone.utc), id='birthday_reminders')
        self.scheduler.add_job(self.broadcast_tick, 'interval', seconds=5, max_instances=1,
                               coalesce=True, misfire_grace_time=30,
                               next_run_time=datetime.now(timezone.utc), id='manual_broadcasts')
        self.scheduler.start()

    async def close(self):
        self.scheduler.shutdown(wait=False)
        await asyncio.sleep(0)  # shutdown is scheduled on the event loop by APScheduler
        if self.tasks:
            await asyncio.gather(*list(self.tasks), return_exceptions=True)
