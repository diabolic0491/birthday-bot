"""Transport-neutral projections and concurrency adapters over existing services."""
import hashlib
import json
from datetime import date
from zoneinfo import ZoneInfo
from sqlalchemy import select

from app.services.versions import VersionConflict
from app.dates import WEEKDAYS, format_date, next_birthday
from app.models import CorporateEvent, Employee, RecipientChat, Role, User, WishlistItem
from app.repositories.access import AccessRepository
from app.services.access import AccessService, AccessDenied, InvalidAction
from app.services.employees import EmployeeService
from app.services.wishlists import WishlistService
from app.services.profiles import ProfileService
from app.services.reminders import ReminderService

STAFF = {Role.ADMIN, Role.MANAGER}


def revision(values):
    return hashlib.sha256(json.dumps(values, sort_keys=True, default=str).encode()).hexdigest()


class MiniAppService:
    def __init__(self, session, actor):
        self.session, self.actor = session, actor
        self.access = AccessService(AccessRepository(session))
        self.employees = EmployeeService(session)
        self.wishes = WishlistService(session)
        self.reminders = ReminderService(session)

    async def require(self, roles=None):
        return await self.access.require(self.actor.telegram_id, private=True, roles=roles)

    async def today(self):
        if hasattr(self, '_today'):
            return self._today
        settings = await self.reminders.repo.settings()
        self._today = (await self.employees.access_repo.now()).astimezone(ZoneInfo(settings.timezone)).date(), settings.leap_policy
        return self._today

    async def dates(self, person):
        today, policy = await self.today()
        day = next_birthday(person['birth_day'], person['birth_month'], today, policy)
        return dict(next_birthday=day.isoformat(), display_date=format_date(day), weekday_ru=WEEKDAYS[day.weekday()],
                    days_until=(day-today).days)

    async def profile(self):
        data = await ProfileService(self.session).get(self.actor.telegram_id, private=True)
        return data | await self.dates(data) if data else None

    async def employee(self, identifier):
        person = await self.employees.get(self.actor.telegram_id, identifier, private=True)
        return await self.employee_projection(person)

    async def employee_projection(self, person):
        """Project a row already authorized by the calling service; no per-row queries."""
        fields = ('id', 'version', 'first_name', 'last_name', 'birth_day', 'birth_month', 'birth_year',
                  'patronymic', 'department', 'position', 'hired_on', 'comment', 'is_active')
        data = {k: getattr(person, k) for k in fields}
        data['hired_display'] = format_date(person.hired_on) if person.hired_on else None
        if data['hired_on']:
            data['hired_on'] = data['hired_on'].isoformat()
        return data | await self.dates(data)

    async def wish(self, identifier, owner):
        actor = await self.require()
        item, _ = await self.wishes._item(actor, identifier, write=True)
        if item.employee_id != owner:
            raise AccessDenied
        return self.wishes._projection(item) | {'estimated_cost': str(item.estimated_cost) if item.estimated_cost is not None else None,
                                                'revision': item.updated_at.isoformat()}

    async def wish_list(self, owner, page):
        result = await self.wishes.list(self.actor.telegram_id, owner, private=True, page=page)
        return dict(items=[await self.wish(item['id'], owner) for item in result['items']], page=page,
                    has_more=len(await self.wishes.repo.items(owner, page+1)) > 0)

    async def wishes_write(self, owner, data, identifier=None):
        actor = await self.require()
        await self.wishes._target(actor, owner, write=True)
        if identifier:
            current = await self.wish(identifier, owner)
            if data.pop('revision', None) != current['revision']:
                raise VersionConflict
            await self.wishes.update(actor.telegram_id, identifier, data, private=True)
        else:
            data.pop('revision', None)
            identifier = await self.wishes.create(actor.telegram_id, data, employee_id=owner, private=True)
        return await self.wish(identifier, owner)

    async def birthdays(self, mode, day, page):
        await self.require(STAFF)
        from app.services.calendar import CalendarService
        today, policy = await self.today()
        start, end, total, entries = await CalendarService(self.session).view(self.actor.telegram_id, private=True,
            mode=mode, day=day or today, kind='birthdays', page=page+1)
        from app.services.birthdays import PAGE_SIZE
        size = PAGE_SIZE if mode == 'all' else 5
        return {'items': [(await self.employee(e.employee_id)) | dict(next_birthday=e.day.isoformat(),display_date=format_date(e.day),weekday_ru=WEEKDAYS[e.day.weekday()],days_until=(e.day-today).days) for e in entries], 'page': page,
                'has_more': total > (page+1)*size, 'start': start.isoformat(), 'end': end.isoformat()}

    async def users(self, page, query='', staff=False, unlinked=False):
        await self.require(STAFF if staff else {Role.ADMIN})
        from app.repositories.dialog_choices import DialogChoiceRepository
        rows = await DialogChoiceRepository(self.session).users(query, page, staff=staff, unlinked=unlinked)
        output = []
        for user, person in rows:
            if staff:
                try:
                    await self.access.require(user.telegram_id, private=True, roles=STAFF)
                except AccessDenied:
                    continue
            recipient = await self.reminders.repo.recipient(user.telegram_id)
            data = dict(id=str(user.telegram_id), name=f'{person.first_name} {person.last_name}' if person else 'Аккаунт без профиля',
                        role=user.role.value, active=user.is_active, employee_id=user.employee_id,
                        started=user.started_at is not None,
                        assigned=bool(recipient and recipient.authorized and recipient.enabled))
            data['revision'] = revision([user.role.value, user.is_active, user.employee_id, user.access_epoch])
            output.append(data)
        return {'items': output, 'page': page, 'has_more': len(rows) == 8}
