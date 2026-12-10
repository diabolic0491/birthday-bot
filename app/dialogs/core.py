import secrets
import time
from dataclasses import dataclass

from aiogram import BaseMiddleware, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Filter
from aiogram.filters.callback_data import CallbackData
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import SimpleEventIsolation
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from app.handlers.common import DENIED
from app.services.access import AccessDenied, InvalidAction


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


def button(text, data):
    return InlineKeyboardButton(text=text[:60], callback_data=data)


class ActiveDialog(Filter):
    async def __call__(self, message, state):
        return await state.get_state() == DialogStates.active.state


async def respond(event, text, markup=None):
    if isinstance(event, CallbackQuery):
        if text == DENIED:
            return await event.answer(text, show_alert=True)
        await event.answer()
        if event.message:
            try:
                await event.message.edit_text(text, reply_markup=markup)
                return
            except TelegramBadRequest:
                await event.message.answer(text, reply_markup=markup)
    else:
        await event.answer(text, reply_markup=markup)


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
            if active and draft.get('expires', 0) <= time.time():
                await state.clear()
                active = False
            if isinstance(event, Message) and event.text:
                command = event.text.split()[0].split('@')[0]
                if command in ('/start', '/menu', '/cancel'):
                    await state.clear()
                    if command == '/cancel':
                        return await self.controller.home(event, data, 'Черновик отменён.')
                    return await handler(event, data)
                if active and event.text.startswith('/'):
                    return await self.controller.render(event, state, 'Завершите или отмените текущий диалог.')
            if active and isinstance(event, CallbackQuery) and not (event.data or '').startswith('dlg:'):
                return await self.controller.offer_leave(event, state)
            return await handler(event, data)


class DialogController:
    def __init__(self, sessions, forms):
        self.sessions, self.forms = sessions, forms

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
                actor = await AccessService(AccessRepository(session)).require(event.from_user.id, private=private)
            await respond(event, notice or 'Главное меню', main_menu(actor.role))
        except AccessDenied:
            await respond(event, DENIED)

    async def begin(self, event, state, name, target=None):
        message = event.message if isinstance(event, CallbackQuery) else event
        private = isinstance(message, Message) and message.chat.type == 'private' and message.chat.id == event.from_user.id
        try:
            async with self.sessions.begin() as session:
                values, snapshot = await self.forms[name].initial(session, event.from_user.id, private, target)
            await state.set_state(DialogStates.active)
            await state.set_data(dict(run=secrets.token_hex(4), revision=0, form=name, target=target,
                                      values=values, snapshot=snapshot, step=len(self.forms[name].fields) if getattr(self.forms[name], 'review_first', False) else 0, editing=False,
                                      expires=time.time() + 1800))
            await self.render(event, state)
        except AccessDenied:
            await state.clear()
            await respond(event, DENIED)
        except InvalidAction:
            await respond(event, 'Действие сейчас недоступно.')

    async def offer_leave(self, event, state):
        draft = await state.get_data()
        await respond(event, 'Отменить незавершённый черновик и вернуться в меню?',
                      InlineKeyboardMarkup(inline_keyboard=[[
                          button('Отменить черновик', self.callback(draft, 'leave')),
                          button('Продолжить', self.callback(draft, 'resume')),
                      ]]))

    async def render(self, event, state, notice=''):
        draft = await state.get_data()
        form = self.forms[draft['form']]
        async with self.sessions.begin() as session:
            await form.authorize(session, event.from_user.id, True, draft)
            if draft['step'] == len(form.fields):
                text = await form.preview(session, draft)
                rows = [[button('Сохранить', self.callback(draft, 'save'))]]
                rows += [[button(f'Изменить — {field.label}', self.callback(draft, 'edit', index))]
                         for index, field in enumerate(form.fields)]
            else:
                field = form.fields[draft['step']]
                text = f'{form.title}\nШаг {draft["step"] + 1} из {len(form.fields)}\n{field.question}'
                rows = []
                if field.choices:
                    options = await form.options(session, event.from_user.id, draft, field)
                    selected = draft.get('selected', [])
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
            rows.append([button('Главное меню', self.callback(draft, 'askleave'))])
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
        if callback and (callback.run != draft['run'] or callback.revision != draft['revision']):
            return await respond(event, 'Эта кнопка устарела. Используйте последний вопрос бота.')
        form = self.forms[draft['form']]
        try:
            async with self.sessions.begin() as session:
                await form.authorize(session, event.from_user.id, private, draft)
                action = callback.action if callback else 'input'
                if action in ('cancel', 'leave'):
                    await state.clear()
                    return await self.home(event, notice='Черновик отменён.')
                if action == 'askleave':
                    return await self.offer_leave(event, state)
                if action == 'save':
                    if draft['step'] != len(form.fields):
                        raise InvalidAction
                    # Consume the button before awaiting the database commit.
                    await state.update_data(revision=draft['revision'] + 1)
                    result = await form.save(session, event.from_user.id, draft)
                elif action == 'edit':
                    index = int(callback.value)
                    if draft['step'] != len(form.fields) or not 0 <= index < len(form.fields):
                        raise InvalidAction
                    draft.update(step=index, editing=True)
                elif action == 'back':
                    draft['step'] = len(form.fields) if draft['editing'] else max(0, draft['step'] - 1)
                    draft['editing'] = False
                elif action == 'page':
                    draft['choice_page'] = max(0, draft.get('choice_page', 0) + int(callback.value))
                elif action in ('input', 'skip', 'choose', 'accept'):
                    if draft['step'] >= len(form.fields):
                        raise InvalidAction
                    field = form.fields[draft['step']]
                    if action == 'skip' and not field.optional:
                        raise InvalidAction
                    if action in ('choose', 'accept') and not field.choices:
                        raise InvalidAction
                    if action == 'choose':
                        options = await form.options(session, event.from_user.id, draft, field)
                        if callback.value not in {key for key, _ in options}:
                            raise InvalidAction
                        if field.multiple:
                            selected = list(draft.get('selected', []))
                            if callback.value in selected:
                                selected.remove(callback.value)
                            else:
                                selected.append(callback.value)
                            draft['selected'] = selected
                    if action == 'input' and (not isinstance(event, Message) or not event.text):
                        raise InvalidAction
                    if action == 'input' and field.choices:
                        if not field.searchable or len(event.text) > 100:
                            raise InvalidAction
                        draft['query'], draft['choice_page'] = event.text.strip(), 0
                    elif not (action == 'choose' and field.multiple):
                        value = None
                        if action == 'input':
                            value = event.text.strip()
                        elif action == 'choose':
                            value = callback.value
                        elif action == 'accept':
                            value = draft.get('selected', [])
                        draft['values'] = await form.validate(session, draft, field, value)
                        draft['step'] = len(form.fields) if draft['editing'] else draft['step'] + 1
                        draft.update(editing=False, choice_page=0, query='', selected=[])
                elif action != 'resume':
                    raise InvalidAction
            if action == 'save':
                await state.clear()
                return await respond(event, *result)
            draft['revision'] += 1
            draft['expires'] = time.time() + 1800
            await state.set_data(draft)
            await self.render(event, state)
        except AccessDenied:
            await state.clear()
            await respond(event, DENIED)
        except DialogConflict as error:
            await state.clear()
            await respond(event, *error.result)
        except (InvalidAction, ValueError):
            await self.render(event, state, 'Проверьте значение и формат. Черновик сохранён.')
