from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from app.dialogs.core import DialogConflict, Field, button
from app.employee_input import parse_employee_data
from app.employee_views import card_keyboard, employee_card
from app.services.access import InvalidAction
from app.services.employees import EmployeeService
from app.services.reminders import ReminderService


class EmployeeForm:
    title = 'Добавление сотрудника'
    fields = (
        Field('name', 'Имя и фамилия', 'Напиши имя и фамилию сотрудника. Для составного имени: имя / фамилия.'),
        Field('birthday', 'День рождения', 'Когда день рождения? Например, 15.06. Год необязателен'),
    )

    async def authorize(self, session, actor_id, private, draft=None):
        await EmployeeService(session)._authorize(actor_id, private)

    async def initial(self, session, actor_id, private, target):
        await self.authorize(session, actor_id, private)
        return {}, None

    async def validate(self, session, draft, field, value):
        values = dict(draft['values'])
        if field.key == 'name':
            from app.services.profiles import parse_name
            values.update(parse_name(value))
        elif field.key in ('birthday', 'hired_on'):
            key = 'др' if field.key == 'birthday' else 'дата_приёма'
            parsed = parse_employee_data(f'{key}={value or ""}')
            expected = {'birth_day', 'birth_month', 'birth_year'} if field.key == 'birthday' else {'hired_on'}
            if parsed.keys() != expected:
                raise InvalidAction
            values.update(parsed)
            if values.get('hired_on'):
                values['hired_on'] = values['hired_on'].isoformat()
        else:
            values[field.key] = value
        # The same validator as command CRUD validates the resulting values.
        EmployeeService(session)._validate(self.decode({
            'first_name': 'Тест', 'last_name': 'Пример', 'birth_day': 1, 'birth_month': 1, **values,
        }))
        return values

    def decode(self, values):
        data = dict(values)
        if data.get('hired_on'):
            data['hired_on'] = datetime.strptime(data['hired_on'], '%Y-%m-%d').date()
        return data

    async def preview(self, session, draft):
        settings = await ReminderService(session).repo.settings()
        values = EmployeeService(session)._validate(self.decode(draft['values']))
        person = SimpleNamespace(id='черновик', is_active=True, **values)
        return 'Проверьте карточку перед сохранением.\n' + employee_card(
            person, None, datetime.now(ZoneInfo(settings.timezone)).date(), settings.leap_policy)

    async def save(self, session, actor_id, draft):
        service = EmployeeService(session)
        person = await service.create(actor_id, self.decode(draft['values']), private=True)
        settings = await ReminderService(session).repo.settings()
        text = 'Сотрудник добавлен.\n' + employee_card(
            person, None, datetime.now(ZoneInfo(settings.timezone)).date(), settings.leap_policy)
        actor = await service.access.require(actor_id, private=True)
        keyboard = card_keyboard(person, actor.role)
        keyboard.inline_keyboard.append([button('Добавить ещё', 'emp:add'), button('Главное меню', 'menu:home')])
        return text, keyboard


class EmployeeEditForm(EmployeeForm):
    review_first = True
    title = 'Редактирование сотрудника'
    fields = (
        Field('last_name', 'Фамилия', 'Введите фамилию. Например, Примеров.'),
        Field('first_name', 'Имя', 'Введите имя. Например, Тест.'),
        Field('patronymic', 'Отчество', 'Введите отчество или пропустите.', optional=True),
        Field('birthday', 'День рождения', 'Введите день рождения ДД.ММ или ДД.ММ.ГГГГ. Например, 29.02.'),
        Field('department', 'Отдел', 'Введите название отдела или пропустите.', optional=True),
        Field('position', 'Должность', 'Введите должность или пропустите.', optional=True),
        Field('hired_on', 'Дата приёма', 'Введите дату приёма ДД.ММ.ГГГГ или пропустите.', optional=True),
        Field('comment', 'Комментарий', 'Введите комментарий или пропустите.', optional=True),
    )


    async def authorize(self, session, actor_id, private, draft=None):
        await super().authorize(session, actor_id, private, draft)
        if draft and draft.get('target'):
            await EmployeeService(session).get(actor_id, draft['target'], private=private)

    async def initial(self, session, actor_id, private, target):
        employee = await EmployeeService(session).get(actor_id, target, private=private)
        keys = ('last_name', 'first_name', 'patronymic', 'birth_day', 'birth_month', 'birth_year',
                'department', 'position', 'hired_on', 'comment')
        values = {key: getattr(employee, key) for key in keys}
        if values['hired_on']:
            values['hired_on'] = values['hired_on'].isoformat()
        return values, employee.version

    async def save(self, session, actor_id, draft):
        service = EmployeeService(session)
        await service.access_repo.lock_changes()
        person = await service.get(actor_id, draft['target'], private=True)
        actor = await service.access.require(actor_id, private=True)
        settings = await ReminderService(session).repo.settings()
        if person.version != draft['snapshot']:
            text = 'Карточка изменилась. Проверьте актуальные данные и начните редактирование заново.\n'
            text += employee_card(person, await service.telegram_id(actor_id, person.id, private=True),
                                  datetime.now(ZoneInfo(settings.timezone)).date(), settings.leap_policy)
            raise DialogConflict((text, card_keyboard(person, actor.role)))
        person = await service.update(actor_id, person.id, self.decode(draft['values']), private=True)
        return ('Изменения сохранены.\n' + employee_card(
            person, await service.telegram_id(actor_id, person.id, private=True),
            datetime.now(ZoneInfo(settings.timezone)).date(), settings.leap_policy),
            card_keyboard(person, actor.role))


class EmployeeLinkForm:
    title = 'Привязка аккаунта'
    fields = (Field('telegram_id', 'Аккаунт', 'Выберите зарегистрированного пользователя или отвяжите текущего.', choices=True, searchable=True),)

    async def authorize(self, session, actor_id, private, draft=None):
        await EmployeeService(session)._authorize(actor_id, private, admin=True)
        if draft and draft.get('target'):
            await EmployeeService(session).get(actor_id, draft['target'], private=private)

    async def initial(self, session, actor_id, private, target):
        await self.authorize(session, actor_id, private)
        person = await EmployeeService(session).get(actor_id, target, private=private)
        return {}, person.version

    async def options(self, session, actor_id, draft, field):
        from app.dialogs.selections import users
        return [('unlink', 'Отвязать текущий аккаунт')] + await users(session, actor_id, draft, unlinked=True)

    async def validate(self, session, draft, field, value):
        return {'telegram_id': int(value) if value not in (None, 'unlink') else None}

    async def preview(self, session, draft):
        person = await EmployeeService(session).get(draft['actor_id'], draft['target'], private=True)
        title = f'{person.last_name} {person.first_name}\n'
        if draft['values'].get('telegram_id'):
            return title + f'Привязать аккаунт Telegram {draft["values"]["telegram_id"]}?'
        return title + 'Отвязать аккаунт? Его доступ будет отключён.'

    async def save(self, session, actor_id, draft):
        service = EmployeeService(session)
        await service.access_repo.lock_changes()
        person = await service.get(actor_id, draft['target'], private=True)
        if person.version != draft['snapshot']:
            raise InvalidAction
        await service.update(actor_id, person.id, draft['values'], private=True)
        return 'Привязка обновлена.', card_keyboard(person, (await service.access.require(actor_id, private=True)).role)
