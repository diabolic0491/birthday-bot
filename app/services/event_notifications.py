from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from app.models import User
from app.reminder_dates import delivery_window
from app.services.access import AccessDenied
from app.services.calendar import CalendarService, Entry, STAFF, month_bounds, occurrences


class EventNotifications:
    def __init__(self, session):
        self.calendar = CalendarService(session)
        self.repo = self.calendar.repo
        self.reminders = self.calendar.reminders
        self.session = session

    async def active_organizer(self, event):
        owner = await self.session.get(User, event.responsible_id)
        try:
            await self.reminders.access.require(owner.telegram_id, private=True, roles=STAFF)
        except AccessDenied:
            return False
        return True

    def window(self, day, settings, event=None, occurrence=None):
        due, expiry = delivery_window(day, settings)
        if event and event.starts_at and day == occurrence:
            starts = datetime.combine(day, event.starts_at, ZoneInfo(settings.timezone))
            due, expiry = min(due, starts), min(expiry, starts + timedelta(minutes=1))
        return due, expiry

    async def save(self, kind, event, occurrence, day, recipient, settings, reasons):
        due, expiry = self.window(day, settings, event, occurrence)
        await self.reminders.repo.save_intent(dict(
            kind=kind, event_key=f'event:{event.id}' if event else 'monthly_summary',
            event_id=event.id if event else None, occurrence=occurrence, scheduled_day=day,
            recipient_id=recipient.id, due_at=due, expires_at=expiry, next_attempt_at=due, reasons=reasons,
        ))

    async def plan(self, today, settings, recipients):
        recipients = [recipient for recipient in recipients if await self.reminders.eligible(recipient)]
        end = today + timedelta(days=7)
        count = 0
        events = await self.repo.scheduled(today, end + timedelta(days=7), staff=True)
        for event in events:
            if not await self.active_organizer(event):
                continue
            audience = set(await self.repo.audience(event.id))
            for occurrence in occurrences(event, today, end + timedelta(days=7), settings.leap_policy):
                for offset in event.days:
                    day = occurrence - timedelta(days=offset)
                    if today <= day <= end:
                        for recipient in recipients:
                            if recipient.id in audience or (event.all_private and recipient.kind == 'private'):
                                await self.save('event', event, occurrence, day, recipient, settings, [str(offset)])
                                count += 1
        for offset in range(8):
            day = today + timedelta(days=offset)
            if day.day == 1:
                for recipient in recipients:
                    if recipient.kind == 'private':
                        await self.save('monthly_summary', None, day, day, recipient, settings, [])
                        count += 1
        return count

    async def prepare(self, row, now):
        recipient = await self.repo.recipient(row.recipient_id)
        if not await self.reminders.eligible(recipient):
            return None, 'recipient_ineligible'
        settings = await self.reminders.repo.settings()
        event = None
        if row.kind == 'event':
            event = await self.repo.get(row.event_id)
            if event is None or event.cancelled or not await self.active_organizer(event):
                return None, 'event_inactive'
            if not (event.all_private and recipient.kind == 'private' or recipient.id in await self.repo.audience(event.id)):
                return None, 'recipient_removed'
            offset = (row.occurrence - row.scheduled_day).days
            if (offset not in event.days or not occurrences(event, row.occurrence, row.occurrence, settings.leap_policy)):
                return None, 'schedule_changed'
        elif recipient.kind != 'private' or row.scheduled_day.day != 1 or row.scheduled_day != row.occurrence:
            return None, 'schedule_changed'
        row.due_at, row.expires_at = self.window(row.scheduled_day, settings, event, row.occurrence)
        if now >= row.expires_at:
            return None, 'expired'
        if now < row.due_at:
            return None, 'not_due'
        if row.attempts > 8:
            return None, 'attempts_exhausted'
        if event:
            text = Entry(row.occurrence, event.title, event_id=event.id, starts_at=event.starts_at, location=event.location).line()
        else:
            start, end = month_bounds(row.occurrence)
            rows = await self.calendar.entries(start, end, settings.leap_policy, recipient_id=recipient.id)
            lines = [f'Сводка за {start:%m.%Y}. Записей: {len(rows)}.']
            for entry in rows:
                line = entry.line()
                if len(('\n'.join(lines) + '\n' + line).encode('utf-16-le')) > 7800:
                    lines.append('Полный список — в разделе «Дни рождения».')
                    break
                lines.append(line)
            text = '\n'.join(lines)
        return (recipient.chat_id, text), None
