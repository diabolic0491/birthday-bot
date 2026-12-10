from zoneinfo import ZoneInfo

from app.dates import format_date, next_birthday
from app.repositories.access import AccessRepository
from app.repositories.events import EventRepository
from app.services.reminders import ReminderService


async def menu_text(session, role):
    from app.models import Role
    role_name = {Role.ADMIN: 'администратор', Role.MANAGER: 'менеджер', Role.EMPLOYEE: 'сотрудник'}[role]
    heading = f'🎂 Birthday Bot\nВаша роль — {role_name}.\n'
    settings = await ReminderService(session).repo.settings()
    today = (await AccessRepository(session).now()).astimezone(ZoneInfo(settings.timezone)).date()
    people = await EventRepository(session).birthdays()
    if not people:
        return heading + 'Активных дней рождения пока нет. Выберите раздел.'
    person = min(people, key=lambda row: (next_birthday(row.birth_day, row.birth_month, today, settings.leap_policy),
                                         row.last_name, row.first_name, row.id))
    day = next_birthday(person.birth_day, person.birth_month, today, settings.leap_policy)
    return heading + f'Ближайший день рождения\n{person.last_name} {person.first_name}\n{format_date(day)}\nВыберите раздел.'
