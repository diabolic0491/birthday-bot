from zoneinfo import ZoneInfo

from aiogram.types import InlineKeyboardMarkup

from app.dates import format_date
from app.dialogs.core import DialogConflict, Field, button
from app.dialogs.selections import employees
from app.models import Role
from app.repositories.access import AccessRepository
from app.services.access import AccessService, InvalidAction


class InvitationForm:
    title = 'Приглашение'
    fields = (
        Field('role', 'Роль', 'Выберите роль нового пользователя.', choices=True),
        Field('employee_id', 'Карточка', 'Выберите сотрудника или пропустите для аккаунта без карточки.', optional=True, choices=True, searchable=True),
        Field('hours', 'Срок', 'Выберите срок приглашения или введите число часов от 1 до 168.', choices=True, custom=True),
    )

    def __init__(self, bot_username):
        self.bot_username = bot_username

    async def authorize(self, session, actor_id, private, draft=None):
        await AccessService(AccessRepository(session)).require(actor_id, private=private, roles={Role.ADMIN})

    async def initial(self, session, actor_id, private, target):
        await self.authorize(session, actor_id, private)
        return {'hours': 24, **({'employee_id': target} if target else {})}, None

    async def options(self, session, actor_id, draft, field):
        if field.key == 'role':
            return [('employee', 'Сотрудник'), ('manager', 'Менеджер'), ('admin', 'Администратор')]
        if field.key == 'hours':
            return [('24', '24 часа'), ('1', '1 час'), ('12', '12 часов'), ('168', '7 дней')]
        return await employees(session, actor_id, draft)

    async def validate(self, session, draft, field, value):
        values = dict(draft['values'])
        values[field.key] = int(value) if field.key in ('employee_id', 'hours') and value is not None else value
        if field.key == 'hours' and not 1 <= values['hours'] <= 168:
            raise InvalidAction
        if field.key == 'role':
            Role(value)
        return values

    async def preview(self, session, draft):
        roles = {'employee': 'сотрудник', 'manager': 'менеджер', 'admin': 'администратор'}
        values = draft['values']
        name = 'без привязки'
        if values.get('employee_id'):
            from app.services.employees import EmployeeService
            person = await EmployeeService(session).get(draft['actor_id'], values['employee_id'], private=True)
            name = f'{person.last_name} {person.first_name}'
        return f'Карточка — {name}\nСоздать приглашение?\nРоль — {roles[values["role"]]}\nСрок — {values["hours"]} ч.'

    async def save(self, session, actor_id, draft):
        values = draft['values']
        row, token = await AccessService(AccessRepository(session)).create_invitation(
            actor_id, Role(values['role']), private=True, hours=values['hours'], employee_id=values.get('employee_id'))
        from app.services.reminders import ReminderService
        settings = await ReminderService(session).repo.settings()
        expiry = row.expires_at.astimezone(ZoneInfo(settings.timezone))
        # The token is returned directly, never placed in the FSM draft.
        return (f'Приглашение готово до {format_date(expiry.date())}, {expiry:%H:%M} ({settings.timezone}).\n'
                f'https://t.me/{self.bot_username}?start={token}', InlineKeyboardMarkup(inline_keyboard=[
                    [button('Управление доступом', 'menu:access')]]))


class AccountForm(InvitationForm):
    title = 'Доступ пользователя'
    review_first = True
    fields = (
        Field('role', 'Роль', 'Выберите роль пользователя.', choices=True),
        Field('active', 'Доступ', 'Включить доступ пользователя?', choices=True),
    )

    async def initial(self, session, actor_id, private, target):
        await self.authorize(session, actor_id, private)
        user = await AccessRepository(session).user(target)
        if user is None:
            raise InvalidAction
        values = {'role': user.role.value, 'active': 'on' if user.is_active else 'off'}
        return values, values.copy()

    async def options(self, session, actor_id, draft, field):
        if field.key == 'active':
            return [('on', 'Включён'), ('off', 'Отключён')]
        return await super().options(session, actor_id, draft, field)

    async def validate(self, session, draft, field, value):
        return {**draft['values'], field.key: value}

    async def preview(self, session, draft):
        labels = {'employee': 'сотрудник', 'manager': 'менеджер', 'admin': 'администратор'}
        values = draft['values']
        return f'Аккаунт Telegram {draft["target"]}\nРоль — {labels[values["role"]]}\nДоступ — {"включён" if values["active"] == "on" else "отключён"}'

    async def save(self, session, actor_id, draft):
        repo = AccessRepository(session)
        await repo.lock_changes()
        current, _ = await self.initial(session, actor_id, True, draft['target'])
        if current != draft['snapshot']:
            text = 'Доступ изменился. Проверьте актуальные настройки.\n' + await self.preview(session, {**draft, 'values': current})
            raise DialogConflict((text, InlineKeyboardMarkup(inline_keyboard=[[button('Открыть пользователя', f'ux:account:{draft["target"]}:0')]])))
        await AccessService(repo).change_user(actor_id, draft['target'], private=True,
                                              role=Role(draft['values']['role']), active=draft['values']['active'] == 'on')
        return 'Доступ пользователя обновлён.', InlineKeyboardMarkup(inline_keyboard=[[button('Пользователи', 'ux:users::0')]])
