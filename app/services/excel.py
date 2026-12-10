import asyncio
import hashlib
import re
import secrets
from datetime import date, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import delete, select

from app.dates import format_date, next_birthday
from app.excel import HEADERS, workbook_bytes, read_employees, ExcelError
from app.models import Collection, CorporateEvent, EmployeeImport, Role
from app.repositories.collections import audit, visible_collection
from app.repositories.excel import ExcelRepository
from app.services.access import AccessDenied, InvalidAction
from app.services.calendar import CalendarService
from app.services.collections import CollectionService
from app.services.employees import EmployeeService
from app.services.reminders import ReminderService


def date_cells(day):
    if day is None:
        return ('', '')
    formatted = format_date(day)
    text, weekday = formatted.split(' (')
    return text, weekday[:-1]


def identity(data):
    return (data['first_name'].strip().casefold(), data['last_name'].strip().casefold(),
            data['birth_day'], data['birth_month'])


def employee_data(data):
    result = dict(data)
    if 'hired_on' in result:
        result['hired_on'] = date.fromisoformat(result['hired_on'])
    return result


class ExcelService:
    def __init__(self, session):
        self.session = session
        self.employees = EmployeeService(session)
        self.repo = ExcelRepository(session)

    async def authorize(self, actor_id, private, *, export=False, write=False):
        return await self.employees._authorize(actor_id, private, admin=export, write=write)

    async def template(self, actor_id, *, private):
        await self.authorize(actor_id, private)
        return workbook_bytes(HEADERS, [], title='Сотрудники')

    async def validate(self, actor, rows):
        known = {(row.first_name.strip().casefold(), row.last_name.strip().casefold(),
                  row.birth_day, row.birth_month) for row in await self.repo.identities()}
        telegram_ids = set()
        errors = []
        for number, data in rows:
            try:
                self.employees._validate(employee_data(data))
                key = identity(data)
                if key in known:
                    errors.append(f'Строка {number}: возможный дубль имени и дня рождения.')
                known.add(key)
                if 'telegram_id' in data:
                    if actor.role != Role.ADMIN:
                        raise AccessDenied
                    value = data['telegram_id']
                    if type(value) is not int or not 0 < value < 2**63 or value in telegram_ids:
                        raise InvalidAction
                    user = await self.employees.access_repo.user(value)
                    if user is None or user.employee_id is not None:
                        raise InvalidAction
                    telegram_ids.add(value)
            except (InvalidAction, AccessDenied, ValueError, TypeError):
                errors.append(f'Строка {number}: неверные поля или недоступная привязка Telegram.')
        return errors

    async def preview(self, actor_id, content, *, private):
        actor = await self.authorize(actor_id, private, write=True)
        rows = await asyncio.to_thread(read_employees, content)
        errors = await self.validate(actor, rows)
        now = await self.employees.access_repo.now()
        await self.repo.cleanup(now)
        await self.session.execute(delete(EmployeeImport).where(EmployeeImport.actor_id == actor.id))
        token = None
        if not errors:
            token = secrets.token_urlsafe(18)
            self.session.add(EmployeeImport(
                actor_id=actor.id, token_digest=hashlib.sha256(token.encode()).hexdigest(),
                payload=[data for _, data in rows], expires_at=now + timedelta(minutes=15),
            ))
        # Only the summary and first few names are returned to Telegram.
        names = [f'{number}. {data.get("last_name", "")} {data.get("first_name", "")}'[:210]
                 for number, data in rows[:5]]
        return len(rows), names, errors, token

    async def resume(self, actor_id, *, private):
        actor = await self.authorize(actor_id, private, write=True)
        now = await self.employees.access_repo.now()
        request = await self.session.scalar(select(EmployeeImport).where(
            EmployeeImport.actor_id == actor.id, EmployeeImport.consumed_at.is_(None),
            EmployeeImport.expires_at > now).execution_options(populate_existing=True))
        if request is None:
            raise ExcelError
        rows = list(enumerate(request.payload, start=2))
        errors = await self.validate(actor, rows)
        token = secrets.token_urlsafe(18)
        request.token_digest = hashlib.sha256(token.encode()).hexdigest()
        names = [f'{number}. {data.get("last_name", "")} {data.get("first_name", "")}'[:210]
                 for number, data in rows[:5]]
        return len(rows), names, errors, token

    async def confirm(self, actor_id, token, *, private, cancel=False):
        actor = await self.authorize(actor_id, private, write=True)
        if not isinstance(token, str) or not re.fullmatch('[A-Za-z0-9_-]{24}', token):
            raise InvalidAction
        request = await self.repo.request(hashlib.sha256(token.encode()).hexdigest())
        now = await self.employees.access_repo.now()
        if request is None or request.actor_id != actor.id or request.expires_at <= now:
            raise InvalidAction
        if cancel:
            await self.session.delete(request)
            return 0
        if request.consumed_at is not None:
            return None
        rows = list(enumerate(request.payload, start=2))
        if await self.validate(actor, rows):
            raise ExcelError
        for _, data in rows:
            await self.employees.create(actor_id, employee_data(data), private=private)
        count = len(rows)
        request.payload, request.consumed_at = [], now
        audit(self.session, actor.id, 'import', request.id, 'confirmed', {'count': count})
        return count

    async def export(self, actor_id, kind, *, private, month=None, collection_id=None):
        actor = await self.authorize(actor_id, private, export=True, write=True)
        if kind in {'collections', 'report'}:
            from app.services.access import SectionUnavailable
            raise SectionUnavailable
        settings = await ReminderService(self.session).repo.settings()
        today = (await self.employees.access_repo.now()).astimezone(ZoneInfo(settings.timezone)).date()
        if kind == 'report' and (type(collection_id) is not int or not 0 < collection_id < 2**31):
            raise InvalidAction
        if kind == 'employees':
            headers = ('ID', 'Имя', 'Фамилия', 'Отчество', 'День', 'Месяц', 'Год',
                       'Дата рождения/ближайшая', 'День недели', 'Отдел', 'Должность',
                       'Дата приёма', 'День недели приёма', 'Комментарий', 'Telegram ID', 'Активен')
            rows = []
            for person, telegram_id in await self.repo.employees():
                born = (date(person.birth_year, person.birth_month, person.birth_day) if person.birth_year
                        else next_birthday(person.birth_day, person.birth_month, today, settings.leap_policy))
                rows.append([person.id, person.first_name, person.last_name, person.patronymic,
                             person.birth_day, person.birth_month, person.birth_year, *date_cells(born),
                             person.department, person.position, *date_cells(person.hired_on), person.comment,
                             str(telegram_id) if telegram_id else '', person.is_active])
        elif kind == 'events':
            headers = ('ID', 'Название', 'Дата', 'День недели', 'Время', 'Место', 'Ежегодно', 'Отменено', 'Ответственный ID', 'Все личные', 'Получатели ID', 'Интервалы')
            events = await self.session.scalars(select(CorporateEvent).order_by(CorporateEvent.id).limit(10001))
            rows = [[e.id, e.title, *date_cells(e.starts_on), e.starts_at.strftime('%H:%M') if e.starts_at else '',
                     e.location, e.annual, e.cancelled, e.responsible_id, e.all_private,
                     ','.join(map(str, await CalendarService(self.session).repo.audience(e.id))),
                     ','.join(map(str, e.days))] for e in events]
        elif kind == 'calendar':
            if type(month) is not date:
                raise InvalidAction
            headers = ('Дата', 'День недели', 'Название', 'Время', 'Место')
            service = CalendarService(self.session)
            start, end, total, _ = await service.view(actor_id, private=private, day=month)
            if total > 10000:
                raise ExcelError
            rows = []
            for page in range(1, (total + 4) // 5 + 1):
                _, _, _, entries = await service.view(actor_id, private=private, day=start, page=page)
                rows.extend([[*date_cells(e.day), e.title, e.starts_at.strftime('%H:%M') if e.starts_at else '',
                              e.location] for e in entries])
        elif kind in ('collections', 'report'):
            headers = ('ID', 'Название', 'Срок', 'День недели', 'Валюта', 'Учтено', 'Расходы', 'Остаток', 'Статус')
            service = CollectionService(self.session)
            if kind == 'report':
                identifiers = [collection_id]
            else:
                identifiers = list(await self.session.scalars(select(Collection.id).where(
                    visible_collection(actor)).order_by(Collection.id).limit(10001)))
            rows = []
            for identifier in identifiers:
                report = await service.report(actor_id, identifier, private=private)
                rows.append([report['id'], report['title'], *date_cells(report['deadline']),
                             report['currency'], report['total'], report['gift_cost'], report['balance'], report['status']])
            if kind == 'report':
                headers += ('Сотрудник', 'Индивидуальный взнос', 'Включён', 'Добровольный отказ')
                if report['is_responsible']:
                    page = 0
                    while True:
                        people = await service.participants(actor_id, collection_id, private=private, page=page)
                        rows.extend([[collection_id, '', '', '', report['currency'], '', '', '', '',
                                      p['name'], p['paid'], p['included'], p['opted_out']] for p in people])
                        if len(people) < 10:
                            break
                        page += 1
                        if len(rows) > 10000:
                            raise ExcelError
                elif report['own']:
                    own = report['own']
                    rows.append([collection_id, '', '', '', report['currency'], '', '', '', '',
                                 'Собственный взнос', own['paid'], own['included'], own['opted_out']])
        else:
            raise InvalidAction
        if len(rows) > 10000:
            raise ExcelError
        data = await asyncio.to_thread(workbook_bytes, headers, rows)
        # No PII or financial values are copied into export audit metadata.
        audit(self.session, actor.id, 'export', kind, 'created', {'count': len(rows)},
              collection_id if kind == 'report' else None)
        return data
