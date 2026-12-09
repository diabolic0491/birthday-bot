from datetime import datetime

from aiogram import F, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import BufferedInputFile, CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from app.excel import LimitedBuffer, MAX_BYTES, ExcelError
from app.handlers.common import execute
from app.keyboards import main_menu
from app.models import Role
from app.services.access import InvalidAction
from app.services.excel import ExcelService

HELP = ('/excel_template — шаблон сотрудников\n'
        'Пришлите .xlsx с подписью /excel_import для предпросмотра.\n'
        'Подтверждение действует 15 минут.\n'
        'Администратору доступны выгрузки:\n'
        '/excel_export employees|events|collections\n'
        '/excel_export calendar ММ.ГГГГ\n'
        '/excel_export report ID_сбора')


def build_excel_router(sessions):
    router = Router(name='excel')

    @router.message(F.text, Command('excel_template', 'excel_export', 'excel_confirm', 'excel_cancel', 'excel_import'))
    async def command_handler(message: Message, command: CommandObject):
        async def action(access, actor_id, private):
            service = ExcelService(access.repo.session)
            args = (command.args or '').split()
            if command.command == 'excel_import':
                return 'Пришлите файл .xlsx с подписью /excel_import.', None
            if command.command == 'excel_template':
                if args:
                    raise InvalidAction
                data = await service.template(actor_id, private=private)
                return BufferedInputFile(data, filename='employees-template.xlsx'), None
            if command.command in ('excel_confirm', 'excel_cancel'):
                if len(args) != 1:
                    raise InvalidAction
                cancel = command.command == 'excel_cancel'
                count = await service.confirm(actor_id, args[0], private=private, cancel=cancel)
                return ('Импорт отменён.' if cancel else 'Импорт уже выполнен.' if count is None
                        else f'Добавлено сотрудников: {count}.'), None
            if not args:
                raise InvalidAction
            kind, *params = args
            kwargs = {}
            if kind == 'calendar' and len(params) == 1:
                kwargs['month'] = datetime.strptime(params[0], '%m.%Y').date()
            elif kind == 'report' and len(params) == 1:
                kwargs['collection_id'] = int(params[0])
            elif params or kind not in ('employees', 'events', 'collections'):
                raise InvalidAction
            data = await service.export(actor_id, kind, private=private, **kwargs)
            return BufferedInputFile(data, filename=f'{kind}.xlsx'), None
        await execute(sessions, message, action, {Role.ADMIN, Role.MANAGER})

    @router.message(F.document, F.caption == '/excel_import')
    async def upload(message: Message):
        async def action(access, actor_id, private):
            service = ExcelService(access.repo.session)
            await service.authorize(actor_id, private)
            document = message.document
            if (not document.file_name or not document.file_name.lower().endswith('.xlsx')
                    or not document.file_size or document.file_size > MAX_BYTES):
                raise ExcelError
            output = LimitedBuffer()
            await message.bot.download(document, destination=output)
            count, names, errors, token = await service.preview(actor_id, output.getvalue(), private=private)
            lines = [f'Предпросмотр. Строк сотрудников: {count}.', *names]
            if errors:
                lines += [f'Ошибок: {len(errors)}.', *errors[:8], 'Исправьте файл и загрузите снова.']
                keyboard = None
            else:
                lines += ['Создаются новые карточки. Подтвердите в течение 15 минут.']
                keyboard = InlineKeyboardMarkup(inline_keyboard=[[
                    InlineKeyboardButton(text='Подтвердить импорт', callback_data=f'excel:confirm:{token}'),
                    InlineKeyboardButton(text='Отмена', callback_data=f'excel:cancel:{token}'),
                ]])
            return '\n'.join(lines), keyboard
        await execute(sessions, message, action, {Role.ADMIN, Role.MANAGER})

    @router.callback_query(F.data.startswith('excel:'))
    async def callback(query: CallbackQuery):
        async def action(access, actor_id, private):
            user = await ExcelService(access.repo.session).authorize(actor_id, private)
            if query.data == 'excel:menu':
                return HELP, main_menu(user.role)
            parts = query.data.split(':')
            if len(parts) != 3 or parts[1] not in ('confirm', 'cancel'):
                raise InvalidAction
            count = await ExcelService(access.repo.session).confirm(
                actor_id, parts[2], private=private, cancel=parts[1] == 'cancel')
            return ('Импорт отменён.' if parts[1] == 'cancel' else 'Импорт уже выполнен.' if count is None
                    else f'Добавлено сотрудников: {count}.'), None
        await execute(sessions, query, action, {Role.ADMIN, Role.MANAGER})
    return router
