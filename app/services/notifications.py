import asyncio
from datetime import timedelta
from zoneinfo import ZoneInfo

from aiogram.exceptions import (
    TelegramAPIError, TelegramBadRequest, TelegramForbiddenError, TelegramNetworkError,
    TelegramRetryAfter, TelegramServerError,
)
from sqlalchemy import select

from app.dates import format_date
from app.models import Employee, NotificationLog, RecipientChat
from app.reminder_dates import birthday_occurrence, delivery_window, reminder_days
from app.repositories.access import AccessRepository
from app.repositories.notifications import NotificationRepository
from app.services.event_notifications import EventNotifications
from app.services.reminders import ReminderService


class NotificationPlanner:
    """Trusted scheduler entry point; recipient permissions are still checked."""

    def __init__(self, session):
        self.session = session

    async def plan(self, now=None):
        access = AccessRepository(self.session)
        await access.lock_changes()
        now = now or await access.now()
        from app.repositories.excel import ExcelRepository
        await ExcelRepository(self.session).cleanup(now)
        service = ReminderService(self.session)
        await service.repo.suppress_forbidden()
        settings = await service.repo.settings()
        today = now.astimezone(ZoneInfo(settings.timezone)).date()
        calendar = await service.repo.calendar()
        recipients = list(await self.session.scalars(select(RecipientChat).where(RecipientChat.enabled.is_(True))))
        recipients = [recipient for recipient in recipients if await service.eligible(recipient)]
        employees = list(await self.session.scalars(select(Employee).where(Employee.is_active.is_(True))))
        count = 0
        for employee in employees:
            for year in (today.year, today.year + 1):
                occurrence = birthday_occurrence(employee, year, settings.leap_policy)
                if occurrence < today:
                    continue
                for recipient in recipients:
                    dates = reminder_days(occurrence, recipient.days, recipient.extra_workday, calendar)
                    for day, reasons in dates.items():
                        if not today <= day <= today + timedelta(days=7):
                            continue
                        due, expiry = delivery_window(day, settings)
                        await service.repo.save_intent(dict(
                            event_key=f'birthday:{employee.id}', employee_id=employee.id,
                            occurrence=occurrence, recipient_id=recipient.id, scheduled_day=day,
                            kind='birthday', reasons=reasons, due_at=due, expires_at=expiry, next_attempt_at=due,
                        ))
                        count += 1
        from app.services.collection_notifications import CollectionNotifications
        count += await EventNotifications(self.session).plan(today, settings, recipients)
        return count + await CollectionNotifications(self.session).plan(now)


class NotificationWorker:
    """Claim and commit before API; acknowledge using a per-attempt fencing token."""

    def __init__(self, sessions, sender):
        self.sessions, self.sender = sessions, sender

    async def _now(self, session, fixed):
        return fixed or await AccessRepository(session).now()

    async def _prepare(self, session, row, now):
        repo = NotificationRepository(session)
        if row.collection_id is not None or row.kind.startswith('collection'):
            return None, 'section_retired'
        if not await repo.is_eligible(row.recipient_id):
            return None, 'recipient_ineligible'
        if row.kind in ('event', 'monthly_summary'):
            return await EventNotifications(session).prepare(row, now)
        if row.collection_id is not None:
            from app.services.collection_notifications import CollectionNotifications
            return await CollectionNotifications(session).prepare(row, now)
        service = ReminderService(session)
        settings = await service.repo.settings()
        employee = await session.get(Employee, row.employee_id) if row.employee_id is not None else None
        recipient = await session.get(RecipientChat, row.recipient_id)
        if row.kind != 'birthday' or employee is None or not employee.is_active:
            return None, 'employee_inactive'
        if not await service.eligible(recipient):
            return None, 'recipient_ineligible'
        if row.occurrence != birthday_occurrence(employee, row.occurrence.year, settings.leap_policy):
            return None, 'birthday_changed'
        dates = reminder_days(row.occurrence, recipient.days, recipient.extra_workday, await service.repo.calendar())
        if row.scheduled_day not in dates:
            return None, 'schedule_changed'
        due, expiry = delivery_window(row.scheduled_day, settings)
        row.due_at, row.expires_at, row.reasons = due, expiry, dates[row.scheduled_day]
        if now >= expiry or now.astimezone(ZoneInfo(settings.timezone)).date() > row.occurrence:
            return None, 'expired'
        if now < due:
            return None, 'not_due'
        if row.attempts > 8:
            return None, 'attempts_exhausted'
        labels = {'0': 'сегодня', '1': 'за 1 день', '3': 'за 3 дня', '7': 'за 7 дней',
                  'workday': 'последний рабочий день перед выходным или праздником'}
        text = (f'🎂 День рождения: {employee.last_name} {employee.first_name}\n'
                f'{format_date(row.occurrence)}\n'
                f'Напоминание: {", ".join(labels[reason] for reason in row.reasons)}.')
        from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
        keyboard = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text='Пожелания', callback_data=f'wish:list:{employee.id}:0'),
            InlineKeyboardButton(text='Карточка', callback_data=f'emp:card:{employee.id}')]])
        return (recipient.chat_id, text, keyboard), None

    async def run_one(self, now=None):
        async with self.sessions.begin() as session:
            claim = await NotificationRepository(session).claim(await self._now(session, now))
        if claim is None:
            return False
        row_id, token = claim
        async with self.sessions.begin() as session:
            repo = NotificationRepository(session)
            row = await session.get(NotificationLog, row_id)
            instant = await self._now(session, now)
            if row.status != 'sending' or row.claim_token != token or row.lease_until <= instant:
                return True
            delivery, reason = await self._prepare(session, row, instant)
            attempts = row.attempts
            if delivery is None:
                if reason == 'not_due':
                    await repo.finish(row_id, token, status='retry', next_attempt_at=row.due_at, last_error=reason)
                else:
                    await repo.finish(row_id, token, status='failed' if reason == 'attempts_exhausted' else 'skipped', last_error=reason)
                return True
        # No DB transaction/permission lock is held during the bounded HTTP call.
        # A revocation after this last check cannot cancel an already in-flight request.
        status, error, uncertain, delay, message_id = 'sent', None, False, 0, None
        try:
            message_id = await asyncio.wait_for(self.sender(*delivery), timeout=30)
        except TelegramRetryAfter as exc:
            status, error, delay = 'retry', 'rate_limited', max(1, exc.retry_after)
        except (TelegramNetworkError, TelegramServerError, TimeoutError, OSError):
            status, error, uncertain = 'retry', 'delivery_uncertain', True
        except (TelegramForbiddenError, TelegramBadRequest):
            status, error = 'failed', 'telegram_rejected'
        except TelegramAPIError:
            status, error = 'failed', 'telegram_api_error'
        except asyncio.CancelledError:
            # Keep the durable sending state; its lease recovery flags uncertainty.
            raise
        except Exception:
            # Never persist/log an exception string: it may contain a token or PII.
            status, error, uncertain = 'failed', 'unexpected_sender_error', True
        async with self.sessions.begin() as session:
            repo = NotificationRepository(session)
            current = await session.get(NotificationLog, row_id)
            instant = await self._now(session, now)
            values = dict(status=status, last_error=error, uncertain=current.uncertain or uncertain)
            if status == 'sent':
                values.update(sent_at=instant, telegram_message_id=message_id)
            elif status == 'retry':
                if attempts >= 8:
                    values['status'] = 'failed'
                    values['last_error'] = 'attempts_exhausted'
                else:
                    values['next_attempt_at'] = instant + timedelta(seconds=delay or min(3600, 30 * 2**(attempts - 1)))
            await repo.finish(row_id, token, **values)
        return True
