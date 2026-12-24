from aiogram.types import InlineKeyboardMarkup

from app.dialogs.core import DialogConflict, Field, button
from app.employee_input import parse_employee_data
from app.services.access import InvalidAction
from app.services.employees import EmployeeService
from app.services.profiles import ProfileService, parse_name


def profile_text(values, *, leap_policy="feb28", today=None):
    if values is None:
        return 'Заполним твой профиль.'
    # The common formatter also supplies the Russian weekday for the next birthday.
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from app.dates import next_birthday, format_date
    today = today or datetime.now(ZoneInfo('Europe/Minsk')).date()
    day = next_birthday(values['birth_day'], values['birth_month'], today, leap_policy)
    birthday = format_date(day)
    if (day.day, day.month) != (values['birth_day'], values['birth_month']):
        birthday = f"{values['birth_day']:02}.{values['birth_month']:02} · ближайшее {birthday}"
    return f"{values['first_name']} {values['last_name']}\n{birthday}" + (
        f"\nГод рождения: {values['birth_year']}" if values.get('birth_year') else '')


def profile_keyboard(role=None):
    from app.models import Role
    parent = "ux:settings::0" if role in {Role.ADMIN, Role.MANAGER} else "menu:home"
    return InlineKeyboardMarkup(inline_keyboard=[
        [button('Изменить имя', 'ux:profile_name::0'), button('Изменить дату', 'ux:profile_date::0')],
        [button('Назад', parent)]])


class ProfileForm:
    title = 'Мой профиль'
    fields = (
        Field('name', 'Имя и фамилия', 'Как тебя зовут? Напиши имя и фамилию. Для составного имени: имя / фамилия.'),
        Field('birthday', 'День рождения', 'Когда у тебя день рождения? Например, 15.06. Год необязателен'),
    )

    def __init__(self, field=None):
        if field:
            self.fields = tuple(f for f in self.fields if f.key == field)

    async def authorize(self, session, actor_id, private, draft=None):
        await ProfileService(session).get(actor_id, private=private)

    async def initial(self, session, actor_id, private, target):
        person = await ProfileService(session).get(actor_id, private=private)
        if person is None and len(self.fields) != 2:
            raise InvalidAction
        return ({k: v for k, v in person.items() if k not in {'id', 'version'}} if person else {},
                person['version'] if person else None)

    async def validate(self, session, draft, field, value):
        values = dict(draft['values'])
        values.update(parse_name(value) if field.key == 'name' else parse_employee_data('др=' + value))
        EmployeeService(session)._validate({'first_name': 'Имя', 'last_name': 'Фамилия',
                                           'birth_day': 1, 'birth_month': 1, **values})
        return values

    async def preview(self, session, draft):
        from app.services.reminders import ReminderService
        settings = await ReminderService(session).repo.settings()
        return profile_text(draft['values'], leap_policy=settings.leap_policy) + '\nСохранить?'

    async def save(self, session, actor_id, draft):
        service = ProfileService(session)
        await service.repo.lock_changes()
        current = await service.get(actor_id, private=True)
        actor = await service.access.require(actor_id, private=True)
        if (current['version'] if current else None) != draft['snapshot']:
            raise DialogConflict(('Профиль изменился. Проверь актуальные данные.\n' + profile_text(current), profile_keyboard(actor.role)))
        values = await service.save(actor_id, draft['values'], private=True,
                                    expected_version=draft['snapshot'])
        from app.services.reminders import ReminderService
        settings = await ReminderService(session).repo.settings()
        return 'Сохранено.\n' + profile_text(values, leap_policy=settings.leap_policy), profile_keyboard(actor.role)
