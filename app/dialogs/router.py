import secrets

from aiogram import F, Router
from aiogram.filters import Filter
from aiogram.types import BufferedInputFile, CallbackQuery, Message

from app.dialogs.core import ActiveDialog, DialogCallback, DialogController, DialogNavigation, respond
from app.dialogs.employees import EmployeeEditForm, EmployeeForm, EmployeeLinkForm
from app.dialogs.access import InvitationForm, AccountForm
from app.dialogs.wishlists import SimpleWishForm, WishlistEditForm
from app.dialogs.profiles import ProfileForm
from app.dialogs.collections import CollectionForm, CollectionEditForm, MoneyForm, MemberForm, KnownMoneyForm
from app.dialogs.confirmations import ConfirmationForm
from app.dialogs.events import EventForm, EventEditForm
from app.dialogs.reminders import PersonalForm, SettingsForm, WorkdayForm, GroupForm
from app.dialogs.files import MonthExportForm, DayForm, MonthViewForm
from app.dialogs.navigation import Browser, BrowseStates, Navigation, markup, nav
from app.excel import LimitedBuffer, MAX_BYTES, ExcelError
from app.handlers.common import execute
from app.services.collections import CollectionService
from app.services.excel import ExcelService


class Browsing(Filter):
    async def __call__(self, message, state=None):
        return state is not None and await state.get_state() == BrowseStates.active.state and not (message.text or '').startswith('/')


def build_dialog_router(sessions, bot_username):
    forms = {
        'employee_add': EmployeeForm(), 'employee_edit': EmployeeEditForm(), 'link': EmployeeLinkForm(),
        'invite': InvitationForm(bot_username), 'account': AccountForm(bot_username),
        'profile': ProfileForm(), 'profile_name': ProfileForm('name'), 'profile_date': ProfileForm('birthday'),
        'wish_add': SimpleWishForm(), 'wish_edit': WishlistEditForm(),
        'collection': CollectionForm(), 'collection_edit': CollectionEditForm(),
        'money': MoneyForm(), 'known_money': KnownMoneyForm(), 'members': MemberForm(),
        'event': EventForm(), 'event_edit': EventEditForm(),
        'personal': PersonalForm(), 'settings': SettingsForm(), 'workday': WorkdayForm(), 'group': GroupForm(),
        'export_calendar': MonthExportForm(), 'calendar_day': DayForm(), 'month_view': MonthViewForm(),
    }
    for action in ('employee_archive', 'employee_restore', 'wish_delete', 'invitation_revoke',
                   'collection_close', 'collection_archive', 'collection_join', 'collection_optout',
                   'collection_remind', 'event_cancel'):
        forms[action] = ConfirmationForm(action)
    class RetiredForm:
        async def authorize(self, *args, **kwargs):
            from app.services.access import SectionUnavailable
            raise SectionUnavailable

        async def initial(self, *args, **kwargs):
            await self.authorize()

    for name in ('collection', 'collection_edit', 'money', 'known_money', 'members', 'group',
                 'collection_close', 'collection_archive', 'collection_join', 'collection_optout', 'collection_remind'):
        forms[name] = RetiredForm()
    controller = DialogController(sessions, forms)
    browser = Browser(sessions)
    router = Router(name='dialogs')

    @router.callback_query(F.data.startswith('collect:') | F.data.regexp(
        r'^ux:(collection|collection_edit|money|known_money|members|remind|participants|history|collection_audit|export_report|reports|group):') | F.data.in_({
        'ux:form:collection:0', 'ux:form:group:0', 'ux:export:collections:0'}))
    async def retired(query: CallbackQuery):
        async def action(access, actor_id, private):
            from app.services.access import SectionUnavailable
            raise SectionUnavailable
        await execute(sessions, query, action)

    @router.callback_query(F.data == 'emp:add')
    async def add_employee(query: CallbackQuery, state):
        await controller.begin(query, state, 'employee_add')

    @router.callback_query(F.data.regexp(r'^emp:(edit|archive|restore):[1-9][0-9]{0,9}$'))
    async def change_employee(query: CallbackQuery, state):
        _, action, value = query.data.split(':')
        await controller.begin(query, state, 'employee_' + action, int(value))

    @router.callback_query(F.data.regexp(r'^wish:(edit|delete):[1-9][0-9]{0,9}$'))
    async def change_wish(query: CallbackQuery, state):
        _, action, value = query.data.split(':')
        await controller.begin(query, state, 'wish_' + action, int(value))

    @router.callback_query(F.data.regexp(r'^collect:(close|archive|join|optout):[1-9][0-9]{0,9}$'))
    async def change_collection(query: CallbackQuery, state):
        _, action, value = query.data.split(':')
        await controller.begin(query, state, 'collection_' + action, int(value))

    @router.callback_query(F.data.in_({'menu:access', 'notify:menu', 'calendar:menu', 'excel:menu', 'collect:help', 'wish:help'}))
    async def section(query: CallbackQuery, state):
        screen = {'menu:access': 'access', 'notify:menu': 'notify', 'calendar:menu': 'calendar',
                  'excel:menu': 'excel', 'collect:help': 'collections', 'wish:help': 'wishlists'}[query.data]
        await browser.show(query, state, screen)

    @router.callback_query(F.data.regexp(r'^(emp:list:(active|archived|all)|wish:directory|collect:list:(open|closed|archived|all)):[0-9]{1,5}$'))
    async def legacy_list(query: CallbackQuery, state):
        parts = query.data.split(':')
        screen = {'emp': 'employees', 'wish': 'wishlists', 'collect': 'collections'}[parts[0]]
        await browser.show(query, state, screen, parts[2] if parts[0] != 'wish' else '', int(parts[-1]))

    @router.callback_query(F.data.regexp(r'^excel:(confirm|cancel):[A-Za-z0-9_-]{24}$'))
    async def finish_import(query: CallbackQuery, state):
        completed = False
        async def action(access, actor_id, private):
            nonlocal completed
            _, operation, token = query.data.split(':')
            count = await ExcelService(access.repo.session).confirm(actor_id, token, private=private, cancel=operation == 'cancel')
            completed = True
            return ('Импорт отменён.' if operation == 'cancel' else 'Импорт уже выполнен.' if count is None
                    else f'Добавлено сотрудников: {count}.'), markup([[nav('Excel', 'excel')]])
        await execute(sessions, query, action)
        if completed:
            await state.clear()

    @router.callback_query(Navigation.filter())
    async def navigate(query: CallbackQuery, callback_data: Navigation, state):
        data = callback_data
        if data.screen in ('resume_upload', 'cancel_upload'):
            current = await state.get_data()
            if not current.get('pending_import') or current.get('upload_run') != data.value:
                return await respond(query, 'Эта кнопка устарела.')
            async def action(access, actor_id, private):
                service = ExcelService(access.repo.session)
                try:
                    count, names, errors, token = await service.resume(actor_id, private=private)
                except ExcelError:
                    await state.clear()
                    return 'Запрос импорта истёк. Загрузите файл заново.', markup([[nav('Excel', 'excel')]])
                if data.screen == 'cancel_upload':
                    await service.confirm(actor_id, token, private=private, cancel=True)
                    await state.clear()
                    return 'Импорт отменён.', markup([[nav('Excel', 'excel')]])
                from app.dialogs.core import button
                rows = [[button('Отмена', f'excel:cancel:{token}')]]
                if not errors:
                    rows.insert(0, [button('Подтвердить импорт', f'excel:confirm:{token}')])
                return f'Предпросмотр. Строк — {count}. Срок подтверждения — 15 минут с загрузки.\n' + '\n'.join(names + errors[:8]), markup(rows)
            return await execute(sessions, query, action)
        starts = {'link': 'link', 'invite': 'invite', 'account': 'account', 'wish_add': 'wish_add',
                  'collection_edit': 'collection_edit', 'money': 'money', 'known_money': 'known_money', 'members': 'members',
                  'event_edit': 'event_edit', 'event_cancel': 'event_cancel', 'group': 'group',
                  'revoke': 'invitation_revoke', 'remind': 'collection_remind'}
        if data.screen in ('profile_name', 'profile_date'):
            return await controller.begin(query, state, data.screen)
        if data.screen == 'form':
            if data.value not in forms:
                return await respond(query, 'Действие недоступно.')
            return await controller.begin(query, state, data.value)
        if data.screen in starts:
            try:
                identifier = int(data.value)
                if data.screen == 'account' and not 0 < identifier < 2**63:
                    raise ValueError
                if data.screen == 'group' and not -(2**63) <= identifier < 0:
                    raise ValueError
                if data.screen not in ('account', 'group') and not 0 < identifier < 2**31:
                    raise ValueError
            except ValueError:
                return await respond(query, 'Действие недоступно.')
            return await controller.begin(query, state, starts[data.screen], identifier)
        if data.screen in ('export_report', 'participants', 'history', 'collection_audit'):
            try:
                identifier = int(data.value)
                if not 0 < identifier < 2**31:
                    raise ValueError
            except ValueError:
                return await respond(query, 'Действие недоступно.')
        if data.screen in ('template', 'export', 'export_report'):
            async def action(access, actor_id, private):
                service = ExcelService(access.repo.session)
                if data.screen == 'template':
                    content = await service.template(actor_id, private=private)
                else:
                    content = await service.export(actor_id, data.value if data.screen == 'export' else 'report',
                                                    private=private, collection_id=int(data.value) if data.screen == 'export_report' else None)
                return BufferedInputFile(content, filename='birthday.xlsx'), None
            return await execute(sessions, query, action)
        if data.screen == 'upload':
            async def action(access, actor_id, private):
                await ExcelService(access.repo.session).authorize(actor_id, private)
                await state.set_state(BrowseStates.active)
                await state.set_data({'screen': 'upload'})
                return 'Пришлите заполненный файл .xlsx. Лимит — 2 МБ и 1000 строк сотрудников.', markup([[nav('Excel', 'excel')]])
            return await execute(sessions, query, action)
        if data.screen in ('participants', 'history', 'collection_audit'):
            async def action(access, actor_id, private):
                service = CollectionService(access.repo.session)
                identifier = int(data.value)
                report = await service.report(actor_id, identifier, private=private)
                if data.screen == 'participants':
                    entries = await service.participants(actor_id, identifier, private=private, page=data.page)
                    text = '\n'.join(f'{row["name"]} — {row["paid"]:.2f} {report["currency"]}' for row in entries) or 'Участников нет.'
                else:
                    entries = await service.history(actor_id, identifier, private=private, page=data.page,
                                                     audit_only=data.screen == 'collection_audit')
                    from app.dates import format_date
                    from app.services.reminders import ReminderService
                    from zoneinfo import ZoneInfo
                    settings = await ReminderService(access.repo.session).calendar_config(actor_id, private=private)
                    lines = []
                    from app.handlers.collections import ACTIONS, audit_details
                    for row in entries:
                        instant = row.created_at.astimezone(ZoneInfo(settings.timezone))
                        line = f'{format_date(instant.date())} {instant:%H:%M} · автор №{row.author_id if data.screen == "history" else row.actor_id} · '
                        if data.screen == 'history':
                            line += f'{row.amount:.2f} {report["currency"]}'
                        else:
                            line += ACTIONS.get(row.action, 'изменение') + ' · ' + audit_details(row.details, report['currency'])[:65]
                        lines.append(line)
                    text = '\n'.join(lines) or 'История пуста.'
                from app.dialogs.core import button
                rows = [[button('К сбору', f'collect:card:{identifier}')]]
                browser.pages(rows, data.screen, data.value, data.page, len(entries), size=10)
                return text, markup(rows)
            return await execute(sessions, query, action)
        current = await state.get_data()
        search = current.get('query', '') if current.get('screen') == data.screen else ''
        await browser.show(query, state, data.screen, data.value, data.page, search)

    @router.callback_query(DialogCallback.filter())
    async def step(query: CallbackQuery, callback_data: DialogCallback, state):
        await controller.handle(query, state, callback_data)

    @router.message(ActiveDialog())
    async def answer(message: Message, state):
        await controller.handle(message, state)

    @router.message(Browsing())
    async def browse_input(message: Message, state):
        current = await state.get_data()
        if current.get('screen') == 'upload':
            async def action(access, actor_id, private):
                service = ExcelService(access.repo.session)
                await service.authorize(actor_id, private)
                document = message.document
                if (document is None or not document.file_name or not document.file_name.lower().endswith('.xlsx')
                        or not document.file_size or document.file_size > MAX_BYTES):
                    raise ExcelError
                output = LimitedBuffer()
                await message.bot.download(document, destination=output)
                count, names, errors, token = await service.preview(actor_id, output.getvalue(), private=private)
                await state.set_data({'screen': 'upload'})
                if errors:
                    return f'Строк — {count}. Ошибок — {len(errors)}.\n' + '\n'.join(errors[:8]), markup([[nav('Загрузить снова', 'upload')]])
                from app.dialogs.core import button
                await state.set_data({'screen': 'upload', 'pending_import': True, 'upload_run': secrets.token_hex(8)})
                return f'Предпросмотр. Строк — {count}. Срок подтверждения — 15 минут с загрузки.\n' + '\n'.join(names), markup([[
                    button('Подтвердить импорт', f'excel:confirm:{token}'),
                    button('Отмена', f'excel:cancel:{token}')]])
            await execute(sessions, message, action)
            return
        if current.get('screen') in ('employees', 'wishlists', 'events', 'users') and message.text and len(message.text) <= 100:
            return await browser.show(message, state, current['screen'], current.get('value', ''), query=message.text.strip())
        await respond(message, 'Выберите действие кнопкой.', markup([]))

    return router, DialogNavigation(controller), controller
