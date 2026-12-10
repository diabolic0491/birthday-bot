from zoneinfo import ZoneInfo

from app.dates import format_date, next_birthday
from app.models import Role
from app.repositories.access import AccessRepository
from app.repositories.events import EventRepository
from app.services.reminders import ReminderService


async def menu_text(session, role):
    if role == Role.EMPLOYEE:
        return 'Привет! Здесь твой профиль и пожелания.'
    settings = await ReminderService(session).repo.settings()
    today = (await AccessRepository(session).now()).astimezone(ZoneInfo(settings.timezone)).date()
    people = await EventRepository(session).birthdays()
    people.sort(key=lambda row: (next_birthday(row.birth_day, row.birth_month, today, settings.leap_policy),
                                 row.last_name, row.first_name, row.id))
    return 'Ближайшие дни рождения\n' + ('\n'.join(
        f'{p.first_name} {p.last_name} · {format_date(next_birthday(p.birth_day, p.birth_month, today, settings.leap_policy))}'
        for p in people[:3]) or 'Пока нет сотрудников.')
