from zoneinfo import ZoneInfo

from aiogram import Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import CallbackQuery, Message

from app.dates import format_date
from app.keyboards import main_menu
from app.handlers.common import execute as execute_action
from app.handlers.employees import build_employee_router
from app.handlers.reminders import build_reminder_router
from app.handlers.collections import build_collection_router
from app.handlers.wishlists import build_wishlist_router
from app.handlers.excel import build_excel_router
from app.dialogs.router import build_dialog_router
from app.handlers.calendar import build_calendar_router
from app.services.reminders import ReminderService
from app.models import Role
from app.services.access import InvalidAction


HELP = (
    'Управление доступом:\n'
    '/invite employee|manager|admin [часы 1–168] [ID сотрудника] — создать приглашение\n'
    '/revoke ID — отозвать приглашение\n'
    '/role Telegram_ID employee|manager|admin — изменить роль\n'
    '/access Telegram_ID on|off — включить или отключить доступ'
)
ROLE_LABELS = {Role.ADMIN: 'администратор', Role.MANAGER: 'менеджер', Role.EMPLOYEE: 'сотрудник'}


def build_router(sessions, bot_username: str, miniapp_url=None):
    router = Router(name='access')

    async def execute(event, action, roles=None):
        await execute_action(sessions, event, action, roles)

    async def menu(service, actor_id, private):
        user = await service.require(actor_id, private=private)
        from app.dialogs.overview import menu_text
        return await menu_text(service.repo.session, user.role), main_menu(user.role, miniapp_url)

    @router.message(CommandStart())
    async def start(message: Message, command: CommandObject, state):
        async def action(service, actor_id, private):
            from app.services.access import InvalidInvitation
            try:
                user = await service.enter_start(actor_id, command.args, private=private)
            except InvalidInvitation:
                if command.args:
                    raise
                return 'Попроси руководителя прислать приглашение.', None
            await ReminderService(service.repo.session).started(actor_id, private=private)
            if user.role == Role.EMPLOYEE and user.employee_id is None:
                return None
            return await menu(service, actor_id, private)
        await execute(message, action, roles=False)
        async with sessions.begin() as session:
            from app.services.access import AccessService, AccessDenied, InvalidInvitation
            from app.repositories.access import AccessRepository
            try:
                user = await AccessService(AccessRepository(session)).require(message.from_user.id,
                    private=message.chat.type == 'private' and message.chat.id == message.from_user.id)
                onboarding = user.role == Role.EMPLOYEE and user.employee_id is None
            except AccessDenied:
                onboarding = False
        if onboarding:
            await controller.begin(message, state, 'profile')

    @router.message(Command('menu'))
    async def show_menu(message: Message):
        await execute(message, menu)

    @router.message(Command('invite'))
    async def invite(message: Message, command: CommandObject):
        async def action(service, actor_id, private):
            args = (command.args or '').split()
            if not 1 <= len(args) <= 3:
                raise InvalidAction
            invitation, token = await service.create_invitation(
                actor_id, Role(args[0]), private=private,
                hours=int(args[1]) if len(args) >= 2 else 24,
                employee_id=int(args[2]) if len(args) == 3 else None,
            )
            expiry = invitation.expires_at.astimezone(ZoneInfo('Europe/Minsk'))
            return (f'Приглашение №{invitation.id}. Действует до '
                    f'{format_date(expiry.date())}, {expiry:%H:%M} (Europe/Minsk).\n'
                    f'https://t.me/{bot_username}?start={token}\n'
                    'Передайте ссылку только приглашённому сотруднику.', None)
        await execute(message, action, roles={Role.ADMIN})

    @router.message(Command('revoke'))
    async def revoke(message: Message, command: CommandObject):
        async def action(service, actor_id, private):
            await service.revoke_invitation(actor_id, int(command.args or ''), private=private)
            return ('Приглашение отозвано.', None)
        await execute(message, action, roles={Role.ADMIN})

    @router.message(Command('role', 'access'))
    async def change_user(message: Message, command: CommandObject):
        async def action(service, actor_id, private):
            args = (command.args or '').split()
            if len(args) != 2:
                raise InvalidAction
            if command.command == 'role':
                kwargs = {'role': Role(args[1])}
            else:
                if args[1] not in {'on', 'off'}:
                    raise InvalidAction
                kwargs = {'active': args[1] == 'on'}
            await service.change_user(actor_id, int(args[0]), private=private, **kwargs)
            return ('Доступ обновлён.', None)
        await execute(message, action, roles={Role.ADMIN})

    @router.callback_query()
    async def callback(query: CallbackQuery):
        async def action(service, actor_id, private):
            if query.data == 'menu:home':
                return await menu(service, actor_id, private)
            if query.data == 'menu:access':
                await service.require(actor_id, private=private, roles={Role.ADMIN})
                return (HELP, main_menu(Role.ADMIN))
            raise InvalidAction
        await execute(query, action)

    @router.message()
    async def fallback(message: Message):
        await execute(message, menu)

    root = Router(name='bot')
    dialogs, navigation, controller = build_dialog_router(sessions, bot_username)
    root.message.outer_middleware(navigation)
    root.callback_query.outer_middleware(navigation)
    root.include_router(dialogs)
    root.include_router(build_excel_router(sessions))
    root.include_router(build_calendar_router(sessions))
    root.include_router(build_wishlist_router(sessions))
    root.include_router(build_collection_router(sessions))
    root.include_router(build_employee_router(sessions))
    root.include_router(build_reminder_router(sessions))
    root.include_router(router)
    return root
