from datetime import datetime
from zoneinfo import ZoneInfo

from aiogram import F, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, Message

from app.employee_input import parse_employee_data
from app.employee_views import card_keyboard, deletion_keyboard, employee_card, list_view
from app.handlers.common import execute
from app.keyboards import main_menu
from app.services.access import InvalidAction
from app.services.employees import EmployeeService, MANAGERS
from app.services.reminders import ReminderService


HELP = (
    'Сотрудники:\n/employees [active|archived|all] [страница] [поиск]\n'
    '/employee ID — карточка\n'
    '/employee_add фамилия=Примеров; имя=Тест; др=29.02\n'
    '/employee_edit ID отдел=Тестовый отдел; должность=Тестовая должность\n'
    'Дополнительные поля: отчество, дата_приёма (ДД.ММ.ГГГГ), комментарий, telegram_id.\n'
    'Дата рождения: ДД.ММ или ДД.ММ.ГГГГ. Пустое значение очищает необязательное поле.\n'
    'Telegram ID связывает уже зарегистрированного пользователя и доступен только администратору.\n'
    'Архив, восстановление и удаление доступны из карточки.'
)


def build_employee_router(sessions):
    router = Router(name='employees')

    async def card(access, actor_id, private, employee_id):
        service = EmployeeService(access.repo.session)
        employee = await service.get(actor_id, employee_id, private=private)
        telegram_id = await service.telegram_id(actor_id, employee_id, private=private)
        actor = await access.require(actor_id, private=private, roles=MANAGERS)
        settings = await ReminderService(access.repo.session).calendar_config(actor_id, private=private)
        text = employee_card(employee, telegram_id, datetime.now(ZoneInfo(settings.timezone)).date(), settings.leap_policy)
        return text, card_keyboard(employee, actor.role)

    async def listing(access, actor_id, private, status='active', page=0, query=''):
        employees, total = await EmployeeService(access.repo.session).search(
            actor_id, private=private, query=query, status=status, page=page,
        )
        return list_view(employees, total, status, page, query)

    @router.message(Command('employees'))
    async def employees(message: Message, command: CommandObject):
        async def action(access, actor_id, private):
            args = (command.args or '').split()
            status = args.pop(0) if args and args[0] in {'active', 'archived', 'all'} else 'active'
            page = int(args.pop(0)) - 1 if args and args[0].isdigit() else 0
            return await listing(access, actor_id, private, status, page, ' '.join(args))
        await execute(sessions, message, action, MANAGERS)

    @router.message(Command('employee'))
    async def employee(message: Message, command: CommandObject):
        async def action(access, actor_id, private):
            return await card(access, actor_id, private, int(command.args or ''))
        await execute(sessions, message, action, MANAGERS)

    @router.message(Command('employee_add', 'employee_edit'))
    async def change(message: Message, command: CommandObject):
        async def action(access, actor_id, private):
            service = EmployeeService(access.repo.session)
            if not command.args:
                return HELP, main_menu((await access.require(actor_id, private=private)).role)
            if command.command == 'employee_add':
                employee = await service.create(actor_id, parse_employee_data(command.args), private=private)
            else:
                employee_id, separator, text = command.args.partition(' ')
                if not separator:
                    raise InvalidAction
                employee = await service.update(actor_id, int(employee_id), parse_employee_data(text), private=private)
            return f'Карточка сотрудника №{employee.id} сохранена. /employee {employee.id}', None
        await execute(sessions, message, action, MANAGERS)

    @router.callback_query(F.data.startswith('emp:'))
    async def callback(query: CallbackQuery):
        async def action(access, actor_id, private):
            service = EmployeeService(access.repo.session)
            args = query.data.split(':')
            if len(args) == 2 and args[1] == 'add':
                return HELP, main_menu((await access.require(actor_id, private=private)).role)
            if len(args) == 4 and args[1] == 'list':
                return await listing(access, actor_id, private, args[2], int(args[3]))
            if len(args) != 3:
                raise InvalidAction
            action, target = args[1:]
            if action == 'card':
                return await card(access, actor_id, private, int(target))
            if action == 'edit':
                await service.get(actor_id, int(target), private=private)
                return f'/employee_edit {int(target)} поле=значение\n{HELP}', main_menu(
                    (await access.require(actor_id, private=private)).role)
            if action in {'archive', 'restore'}:
                await service.set_active(actor_id, int(target), action == 'restore', private=private)
                return ('Сотрудник архивирован.' if action == 'archive' else 'Сотрудник восстановлен.'), None
            if action == 'delete':
                employee, token = await service.request_delete(actor_id, int(target), private=private)
                text = (f'Удалить сотрудника №{employee.id}: {employee.last_name} {employee.first_name}?\n'
                        'Карточка и её вишлист будут удалены, доступ связанной учётной записи отключён, '
                        'неиспользованные приглашения отозваны. Подтвердите в течение 10 минут.')
                return text, deletion_keyboard(token)
            if action in {'confirm', 'cancel'}:
                await service.confirm_delete(actor_id, target, private=private, cancel=action == 'cancel')
                return ('Удаление отменено.' if action == 'cancel' else 'Сотрудник удалён.'), None
            raise InvalidAction
        await execute(sessions, query, action, MANAGERS)

    return router
