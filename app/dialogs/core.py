import secrets
import time
from zoneinfo import ZoneInfoNotFoundError
from dataclasses import dataclass

from aiogram import BaseMiddleware
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Filter
from aiogram.filters.callback_data import CallbackData
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import SimpleEventIsolation
from aiogram.types import BufferedInputFile, LinkPreviewOptions, CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from app.handlers.common import DENIED
from app.services.access import AccessDenied, SectionUnavailable, InvalidAction


class DialogConflict(Exception):
    def __init__(self, result):
        self.result = result


class DialogStates(StatesGroup):
    active = State()


class DialogCallback(CallbackData, prefix='dlg'):
    run: str
    revision: int
    action: str
    value: str = ''


@dataclass(frozen=True)
class Field:
    key: str
    label: str
    question: str
    optional: bool = False
    choices: bool = False
    multiple: bool = False
    searchable: bool = False
    custom: bool = False


def button(text, data):
    return InlineKeyboardButton(text=text[:60], callback_data=data)


class ActiveDialog(Filter):
    async def __call__(self, message, state=None):
        return state is not None and await state.get_state() == DialogStates.active.state


async def respond(event, text, markup=None):
    if isinstance(text, BufferedInputFile):
        if isinstance(event, CallbackQuery):
            await event.answer()
            await event.message.answer_document(text)
        else:
            await event.answer_document(text)
        return
    if isinstance(event, CallbackQuery):
        if text == DENIED:
            return await event.answer(text, show_alert=True)
        await event.answer()
        if event.message:
            try:
                await event.message.edit_text(text, reply_markup=markup, link_preview_options=LinkPreviewOptions(is_disabled=True))
                return
            except TelegramBadRequest as error:
                if 'message is not modified' in error.message:
                    return
                await event.message.answer(text, reply_markup=markup, link_preview_options=LinkPreviewOptions(is_disabled=True))
    else:
        await event.answer(text, reply_markup=markup, link_preview_options=LinkPreviewOptions(is_disabled=True))


class DialogNavigation(BaseMiddleware):
    """Serialize a user's messages and callbacks, including legacy entry points."""

    def __init__(self, controller):
        self.controller = controller
        self.isolation = SimpleEventIsolation()

    async def __call__(self, handler, event, data):
        state = data.get('state')
        if state is None:
            return await handler(event, data)
        async with self.isolation.lock(key=state.key):
            draft = await state.get_data()
            active = await state.get_state() == DialogStates.active.state
            pending_import = draft.get('pending_import', False)
            message = event.message if isinstance(event, CallbackQuery) else event
            private = (isinstance(message, Message) and message.chat.type == 'private'
                       and event.from_user is not None and message.chat.id == event.from_user.id)
            if (active or pending_import) and not private:
                await state.clear()
                return await respond(event, DENIED)
            if active and draft.get('expires', 0) <= time.time():
                await state.clear()
                active = False
            if isinstance(event, Message) and event.text:
                command = (event.text.split() or [''])[0].split('@')[0]
                if command in ('/start', '/menu', '/cancel'):
                    if pending_import:
                        from app.services.excel import ExcelService
                        try:
                            async with self.controller.sessions.begin() as session:
                                session.info["audit_source"]="bot"
                                service = ExcelService(session)
                                _, _, _, token = await service.resume(event.from_user.id, private=event.chat.type == 'private')
                                await service.confirm(event.from_user.id, token, private=True, cancel=True)
                        except (AccessDenied, InvalidAction):
                            pass
                    await state.clear()
                    if command == '/cancel':
                        return await self.controller.home(event, data, 'Черновик отменён.')
                    return await handler(event, data)
                if active and event.text.startswith('/'):
                    return await self.controller.render(event, state, 'Завершите или отмените текущий диалог.')
            if pending_import and isinstance(event, CallbackQuery):
                from app.services.excel import ExcelService
                try:
                    async with self.controller.sessions.begin() as session:
                        session.info["audit_source"]="bot"
                        await ExcelService(session).authorize(event.from_user.id, private)
                except AccessDenied:
                    await state.clear()
                    return await respond(event, DENIED)
            if pending_import and isinstance(event, CallbackQuery) and not (event.data or '').startswith(
                    ('excel:confirm:', 'excel:cancel:', 'ux:resume_upload:', 'ux:cancel_upload:')):
                from app.dialogs.navigation import markup, nav
                return await respond(event, 'Отменить неподтверждённый импорт или продолжить предпросмотр?',
                                     markup([[nav('Отменить импорт', 'cancel_upload', draft['upload_run']),
                                              nav('Продолжить импорт', 'resume_upload', draft['upload_run'])]]))
            if active and isinstance(event, CallbackQuery) and not (event.data or '').startswith('dlg:'):
                try:
                    async with self.controller.sessions.begin() as session:
                        session.info["audit_source"]="bot"
                        await self.controller.forms[draft['form']].authorize(
                            session, event.from_user.id, True, draft)
                except AccessDenied:
                    await state.clear()
                    return await respond(event, DENIED)
                return await self.controller.offer_leave(event, state)
            return await handler(event, data)


class DialogController:
    def __init__(self, sessions, forms):
        self.sessions, self.forms = sessions, forms

    def fields(self, form, draft):
        return form.fields_for(draft) if hasattr(form, 'fields_for') else form.fields

    def callback(self, draft, action, value=''):
        return DialogCallback(run=draft['run'], revision=draft['revision'], action=action, value=str(value)).pack()

    async def home(self, event, data=None, notice=''):
        from app.keyboards import main_menu
        from app.repositories.access import AccessRepository
        from app.services.access import AccessService
        message = event.message if isinstance(event, CallbackQuery) else event
        private = isinstance(message, Message) and message.chat.type == 'private' and message.chat.id == event.from_user.id
        try:
            async with self.sessions.begin() as session:
                session.info["audit_source"]="bot"
                session.info['bot'] = event.bot
                actor = await AccessService(AccessRepository(session)).require(event.from_user.id, private=private)
                from app.dialogs.overview import menu_text
                text = await menu_text(session, actor.role)
            await respond(event, notice + '\n' + text if notice else text, main_menu(actor.role))
        except AccessDenied:
            await respond(event, DENIED)

    async def begin(self, event, state, name, target=None):
        if target is not None and name not in ('group', 'account') and not 0 < target < 2**31:
            return await respond(event, 'Действие недоступно.')
        message = event.message if isinstance(event, CallbackQuery) else event
        private = isinstance(message, Message) and message.chat.type == 'private' and message.chat.id == event.from_user.id
        try:
            async with self.sessions.begin() as session:
                session.info["audit_source"]="bot"
                session.info['bot'] = event.bot
                values, snapshot = await self.forms[name].initial(session, event.from_user.id, private, target)
            await state.set_state(DialogStates.active)
            draft = dict(run=secrets.token_hex(8), revision=0, form=name, target=target,
                                      values=values, snapshot=snapshot, step=0, editing=False,
                                      actor_id=event.from_user.id, expires=time.time() + 1800)
            if (getattr(self.forms[name], 'review_first', False) or
                    getattr(self.forms[name], 'review_existing', False) and target is not None):
                draft['step'] = len(self.fields(self.forms[name], draft))
            await state.set_data(draft)
            await self.render(event, state)
        except SectionUnavailable:
            await state.clear()
            await respond(event, 'Этот раздел больше недоступен')
        except AccessDenied:
            await state.clear()
            await respond(event, DENIED)
        except InvalidAction:
            await state.clear()
            await self.home(event, notice='Действие сейчас недоступно.')

    async def offer_leave(self, event, state):
        draft = await state.get_data()
        draft['revision'] += 1
        await state.set_data(draft)
        await respond(event, 'Отменить незавершённый черновик и вернуться в меню?',
                      InlineKeyboardMarkup(inline_keyboard=[[
                          button('Отменить черновик', self.callback(draft, 'leave')),
                          button('Продолжить', self.callback(draft, 'resume')),
                      ]]))

    async def render(self, event, state, notice=''):
        draft = await state.get_data()
        form = self.forms[draft['form']]
        fields = self.fields(form, draft)
        async with self.sessions.begin() as session:
            session.info["audit_source"]="bot"
            session.info['bot'] = event.bot
            await form.authorize(session, event.from_user.id, True, draft)
            if draft['step'] == len(fields):
                text = await form.preview(session, draft)
                rows = [[button(getattr(form, 'submit_label', 'Сохранить'), self.callback(draft, 'save'))]]
                rows += [[button(f'Изменить — {field.label}', self.callback(draft, 'edit', index))]
                         for index, field in enumerate(fields)]
            else:
                field = fields[draft['step']]
                text = f'{form.title}\nШаг {draft["step"] + 1} из {len(fields)}\n{field.question}'
                rows = []
                if field.choices:
                    options = await form.options(session, event.from_user.id, draft, field)
                    selected = draft.get('selected', draft['values'].get(field.key) or []) if field.multiple else []
                    rows += [[button(('✓ ' if key in selected else '') + label,
                                     self.callback(draft, 'choose', key))] for key, label in options]
                    if field.multiple:
                        rows.append([button('Готово', self.callback(draft, 'accept'))])
                    navigation = []
                    if draft.get('choice_page', 0):
                        navigation.append(button('Предыдущие', self.callback(draft, 'page', -1)))
                    if len(options) >= 8:
                        navigation.append(button('Следующие', self.callback(draft, 'page', 1)))
                    if navigation:
                        rows.append(navigation)
                    if field.searchable:
                        text += '\nДля поиска отправьте имя или часть названия.'
                if field.optional:
                    rows.append([button('Пропустить' if not draft['editing'] else 'Очистить',
                                        self.callback(draft, 'skip'))])
            rows.append([button('Назад', self.callback(draft, 'back')),
                         button('Отмена', self.callback(draft, 'cancel'))])
        await respond(event, (notice + '\n\n' if notice else '') + text,
                      InlineKeyboardMarkup(inline_keyboard=rows))

    async def handle(self, event, state, callback=None):
        message = event.message if isinstance(event, CallbackQuery) else event
        private = isinstance(message, Message) and message.chat.type == 'private' and message.chat.id == event.from_user.id
        draft = await state.get_data()
        if (await state.get_state() != DialogStates.active.state or not draft
                or draft.get('expires', 0) <= time.time()):
            await state.clear()
            return await self.home(event, notice='Черновик завершён или истёк. После перезапуска начните заново.')
        form = self.forms[draft['form']]
        try:
            async with self.sessions.begin() as session:
                session.info["audit_source"]="bot"
                session.info['bot'] = event.bot
                await form.authorize(session, event.from_user.id, private, draft)
                fields = self.fields(form, draft)
                if callback and (callback.run != draft['run'] or callback.revision != draft['revision']):
                    return await respond(event, 'Эта кнопка устарела. Используйте последний вопрос бота.')
                action = callback.action if callback else 'input'
                if action in ('cancel', 'leave'):
                    await state.clear()
                    return await self.home(event, notice='Черновик отменён.')
                if action == 'askleave':
                    return await self.offer_leave(event, state)
                if action == 'save':
                    if draft['step'] != len(fields):
                        raise InvalidAction
                    # Consume the button before awaiting the database commit.
                    await state.update_data(revision=draft['revision'] + 1)
                    result = await form.save(session, event.from_user.id, draft)
                elif action == 'edit':
                    index = int(callback.value)
                    if draft['step'] != len(fields) or not 0 <= index < len(fields):
                        raise InvalidAction
                    draft.update(step=index, editing=True, choice_page=0, query='')
                    draft.pop('selected', None)
                elif action == 'back':
                    if draft['step'] == 0 and not draft['editing']:
                        return await self.offer_leave(event, state)
                    draft['step'] = len(fields) if draft['editing'] else max(0, draft['step'] - 1)
                    draft.update(editing=False, choice_page=0, query='')
                    draft.pop('selected', None)
                elif action == 'page':
                    if draft['step'] >= len(fields) or not fields[draft['step']].choices or callback.value not in ('1', '-1'):
                        raise InvalidAction
                    draft['choice_page'] = min(10000, max(0, draft.get('choice_page', 0) + int(callback.value)))
                elif action in ('input', 'skip', 'choose', 'accept'):
                    if draft['step'] >= len(fields):
                        raise InvalidAction
                    field = fields[draft['step']]
                    if action == 'skip' and not field.optional:
                        raise InvalidAction
                    if action in ('choose', 'accept') and not field.choices:
                        raise InvalidAction
                    if action == 'accept' and not field.multiple:
                        raise InvalidAction
                    if action == 'choose':
                        options = await form.options(session, event.from_user.id, draft, field)
                        if callback.value not in {key for key, _ in options}:
                            raise InvalidAction
                        if field.multiple:
                            selected = list(draft.get('selected', draft['values'].get(field.key) or []))
                            if callback.value in selected:
                                selected.remove(callback.value)
                            else:
                                selected.append(callback.value)
                            draft['selected'] = selected
                    extracted = None
                    if action == 'input':
                        if not isinstance(event, Message):
                            raise InvalidAction
                        extracted = form.input_value(event, field) if hasattr(form, 'input_value') else event.text
                        if extracted is None:
                            raise InvalidAction
                    if action == 'input' and field.choices and not field.custom:
                        if not field.searchable or len(extracted) > 100:
                            raise InvalidAction
                        draft['query'], draft['choice_page'] = extracted.strip(), 0
                    elif not (action == 'choose' and field.multiple):
                        value = None
                        if action == 'input':
                            value = extracted.strip()
                        elif action == 'choose':
                            value = callback.value
                        elif action == 'accept':
                            value = draft.get('selected', draft['values'].get(field.key) or [])
                        draft['values'] = await form.validate(session, draft, field, value)
                        if field.key in getattr(form, 'branch_fields', ()):
                            draft['editing'] = False
                        draft['step'] = (len(self.fields(form, draft)) if draft['editing'] else draft['step'] + 1)
                        draft.update(editing=False, choice_page=0, query='')
                        draft.pop('selected', None)
                        if getattr(form, 'immediate', False) and draft['step'] == len(fields):
                            draft['request_key'] = f'{event.bot.id}:{event.from_user.id}:{event.message_id}'
                            result = await form.save(session, event.from_user.id, draft)
                            action = 'save'
                elif action != 'resume':
                    raise InvalidAction
            if action == 'save':
                await state.clear()
                return await respond(event, *result)
            draft['revision'] += 1
            draft['expires'] = time.time() + 1800
            await state.set_data(draft)
            await self.render(event, state)
        except SectionUnavailable:
            await state.clear()
            await respond(event, 'Этот раздел больше недоступен')
        except AccessDenied:
            await state.clear()
            await respond(event, DENIED)
        except DialogConflict as error:
            await state.clear()
            await respond(event, *error.result)
        except (InvalidAction, ValueError, OverflowError, ZoneInfoNotFoundError):
            await self.render(event, state, 'Проверьте значение и формат. Черновик сохранён.')
