from zoneinfo import ZoneInfo

from aiogram import Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import CallbackQuery, Message

from app.dates import format_date
from app.keyboards import main_menu
from app.models import Role
from app.repositories.access import AccessRepository
from app.services.access import AccessDenied, AccessService, InvalidAction, InvalidInvitation


DENIED = 'Доступ запрещён. Используйте личный чат и действующее приглашение.'
HELP = (
    'Управление доступом:\n'
    '/invite employee|manager|admin [часы 1–168] [ID сотрудника] — создать приглашение\n'
    '/revoke ID — отозвать приглашение\n'
    '/role Telegram_ID employee|manager|admin — изменить роль\n'
    '/access Telegram_ID on|off — включить или отключить доступ'
)
ROLE_LABELS = {Role.ADMIN: 'администратор', Role.MANAGER: 'менеджер', Role.EMPLOYEE: 'сотрудник'}


def build_router(sessions, bot_username: str):
    router = Router(name='access')

    async def execute(event, action, roles=None):
        message = event.message if isinstance(event, CallbackQuery) else event
        actor_id = event.from_user.id if event.from_user else 0
        private = (isinstance(message, Message) and message.chat.type == 'private'
                   and message.chat.id == actor_id)
        try:
            async with sessions.begin() as session:
                service = AccessService(AccessRepository(session))
                # Registration is the only action open to an unknown user.
                if roles is not False:
                    await service.require(actor_id, private=private, roles=roles)
                elif not private:
                    raise AccessDenied
                result = await action(service, actor_id, private)
        except AccessDenied:
            result = (DENIED, None)
        except InvalidInvitation:
            result = ('Приглашение недействительно, истекло или уже использовано.', None)
        except (InvalidAction, ValueError, IndexError):
            result = ('Действие недоступно или неверный формат команды. /menu', None)
        # Send only after commit; a Telegram failure cannot roll back a consumed invite.
        if isinstance(event, CallbackQuery):
            if result[1] is None:
                await event.answer(result[0], show_alert=True)
            else:
                await event.answer()
                await message.answer(result[0], reply_markup=result[1])
        else:
            await event.answer(result[0], reply_markup=result[1])

    async def menu(service, actor_id, private):
        user = await service.require(actor_id, private=private)
        return (f'🎂 Birthday Bot\nВаша роль: {ROLE_LABELS[user.role]}.\n'
                'Модули сотрудников и уведомлений пока не реализованы.', main_menu(user.role))

    @router.message(CommandStart())
    async def start(message: Message, command: CommandObject):
        async def action(service, actor_id, private):
            if command.args:
                await service.redeem(actor_id, command.args, private=private)
            return await menu(service, actor_id, private)
        await execute(message, action, roles=False)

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

    return router
