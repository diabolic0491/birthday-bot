from app.audit import snapshot
from calendar import monthrange
from dataclasses import dataclass
from datetime import date, time, timedelta
from zoneinfo import ZoneInfo

from app.dates import format_date, next_birthday
from app.models import CorporateEvent, Role
from app.repositories.collections import audit
from app.repositories.events import EventRepository
from app.services.access import InvalidAction
from app.services.birthdays import PAGE_SIZE, ordered_birthdays
from app.services.reminders import ReminderService

STAFF = {Role.ADMIN, Role.MANAGER}
FIELDS = {'title', 'starts_on', 'starts_at', 'location', 'annual', 'responsible', 'recipients', 'days'}


def month_bounds(day):
    return day.replace(day=1), day.replace(day=monthrange(day.year, day.month)[1])


def occurrences(event, start, end, policy):
    if not event.annual:
        return [event.starts_on] if start <= event.starts_on <= end else []
    days = (next_birthday(event.starts_on.day, event.starts_on.month, date(year, 1, 1), policy)
            for year in range(max(start.year, event.starts_on.year), end.year + 1))
    return [day for day in days if start <= day <= end]


@dataclass(frozen=True)
class Entry:
    day: date
    title: str
    event_id: int | None = None
    employee_id: int | None = None
    starts_at: time | None = None
    location: str | None = None

    def line(self):
        label = 'Событие' if self.event_id else 'День рождения'
        clock = f' {self.starts_at:%H:%M}' if self.starts_at else ''
        place = f' · {self.location}' if self.location else ''
        return f'{format_date(self.day)}{clock} — {label}: {self.title}{place}'


class CalendarService:
    def __init__(self, session):
        self.session = session
        self.repo = EventRepository(session)
        self.reminders = ReminderService(session)

    async def _staff(self, actor_id, private, *, write=False):
        if write:
            await self.reminders.access_repo.lock_changes()
        return await self.reminders.access.require(actor_id, private=private, roles=STAFF)

    async def _event(self, identifier):
        if type(identifier) is not int or not 1 <= identifier < 2**31:
            raise InvalidAction
        event = await self.repo.get(identifier)
        if event is None or event.cancelled:
            raise InvalidAction
        return event

    async def inspect(self, actor_id, identifier, *, private):
        await self._staff(actor_id, private)
        event = await self._event(identifier)
        return event, await self.repo.audience(identifier)

    async def responsible_telegram_id(self, actor_id, identifier, *, private):
        from app.models import User
        event, _ = await self.inspect(actor_id, identifier, private=private)
        return (await self.session.get(User, event.responsible_id)).telegram_id

    async def save(self, actor_id, data, *, private, identifier=None):
        actor = await self._staff(actor_id, private, write=True)
        if not isinstance(data, dict) or not data or data.keys() - FIELDS:
            raise InvalidAction
        creating = identifier is None
        event = CorporateEvent(responsible_id=actor.id) if creating else await self._event(identifier)
        before=snapshot(event) if not creating else None
        for key in ('title', 'location'):
            value = data.get(key, getattr(event, key))
            if value is None and key == 'location':
                continue
            if (not isinstance(value, str) or not 1 <= len(value.strip()) <= 160
                    or any(not c.isprintable() for c in value)):
                raise InvalidAction
            setattr(event, key, value.strip())
        if 'location' in data and data['location'] is None:
            event.location = None
        day = data.get('starts_on', event.starts_on)
        if type(day) is not date or not 1 <= day.year <= 9998:
            raise InvalidAction
        event.starts_on = day
        if 'starts_at' in data:
            value = data['starts_at']
            if value is not None and (type(value) is not time or value.tzinfo or value.second or value.microsecond):
                raise InvalidAction
            event.starts_at = value
        if 'annual' in data:
            if type(data['annual']) is not bool:
                raise InvalidAction
            event.annual = data['annual']
        if 'days' in data:
            days = data['days']
            self.reminders.validate_preferences(True, days, False)
            event.days = sorted(set(days), reverse=True)
        if 'responsible' in data:
            telegram_id = data['responsible']
            if type(telegram_id) is not int or not 0 < telegram_id < 2**63:
                raise InvalidAction
            owner = await self.reminders.access.require(telegram_id, private=True, roles=STAFF)
            event.responsible_id = owner.id
        if 'recipients' in data:
            ids = data['recipients']
            event.all_private = ids is None
            if ids is not None:
                if not isinstance(ids, list) or not ids:
                    raise InvalidAction
                for item in ids:
                    if type(item) is not int or not 0 < item < 2**31:
                        raise InvalidAction
                    if not await self.reminders.eligible(await self.repo.recipient(item)):
                        raise InvalidAction
        if not creating:
            event.version += 1
        self.session.add(event)
        await self.session.flush()
        if 'recipients' in data:
            await self.repo.replace_audience(event.id, set(data['recipients'] or []))
        audit(self.session, actor.id, 'event', event.id, 'created' if creating else 'updated',
              {'fields': sorted(data)},before=before)
        return event.id

    async def cancel(self, actor_id, identifier, *, private):
        actor = await self._staff(actor_id, private, write=True)
        event = await self._event(identifier)
        before=snapshot(event)
        event.cancelled = True
        event.version += 1
        audit(self.session, actor.id, 'event', event.id, 'cancelled',before=before)

    async def entries(self, start, end, policy, *, recipient_id, staff=False, kind='all'):
        """Internal projection shared by authorized calendar reads and the scheduler."""
        rows = []
        if kind != 'events':
            for person in await self.repo.birthdays():
                for year in range(start.year, end.year + 1):
                    day = next_birthday(person.birth_day, person.birth_month, date(year, 1, 1), policy)
                    if start <= day <= end:
                        rows.append(Entry(day, f'{person.last_name} {person.first_name}', employee_id=person.id))
        if kind != 'birthdays':
            for event in await self.repo.scheduled(start, end, recipient_id=recipient_id, staff=staff):
                for day in occurrences(event, start, end, policy):
                    rows.append(Entry(day, event.title, event_id=event.id, starts_at=event.starts_at, location=event.location))
        return sorted(rows, key=lambda row: (row.day, row.starts_at or time.min, row.title, row.event_id or 0))

    async def view(self, actor_id, *, private, mode='month', day=None, kind='all', page=1):
        actor = await self.reminders.authorize(actor_id, private)
        if kind not in ('all', 'birthdays', 'events') or type(page) is not int or not 1 <= page <= 10000:
            raise InvalidAction
        settings = await self.reminders.repo.settings()
        if day is None:
            day = (await self.reminders.access_repo.now()).astimezone(ZoneInfo(settings.timezone)).date()
        if type(day) is not date or not 1 <= day.year <= 9998:
            raise InvalidAction
        if mode == 'all' and kind == 'birthdays':
            ordered = ordered_birthdays(await self.repo.birthdays(), day, settings.leap_policy)
            rows = [Entry(occurrence, f'{p.last_name} {p.first_name}', employee_id=p.id) for occurrence, p in ordered]
            end = rows[-1].day if rows else day
            return day, end, len(rows), rows[(page - 1) * PAGE_SIZE:page * PAGE_SIZE]
        if mode in ('month', 'summary'):
            start, end = month_bounds(day)
        elif mode == 'day':
            start = end = day
        elif mode == 'upcoming':
            start, end = day, day + timedelta(days=29)
        else:
            raise InvalidAction
        recipient = await self.reminders.repo.recipient(actor_id)
        rows = await self.entries(start, end, settings.leap_policy, recipient_id=recipient.id if recipient else None,
                                  staff=actor.role in STAFF, kind=kind)
        return start, end, len(rows), rows[(page - 1) * 5:page * 5]
