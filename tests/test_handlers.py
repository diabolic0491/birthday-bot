from datetime import datetime, timezone
from unittest.mock import AsyncMock

import pytest
from aiogram import Bot, Dispatcher
from aiogram.methods import AnswerCallbackQuery, SendMessage
from aiogram.types import CallbackQuery, Chat, Message, Update, User as TelegramUser

from app.handlers.access import build_router
from app.models import Role
from tests.test_access import invite, register


@pytest.fixture
def telegram(db):
    # All API calls are intercepted; no real messages or credentials.
    bot = Bot('123456:synthetic_test_token')
    bot.session = AsyncMock()
    dispatcher = Dispatcher()
    dispatcher.include_router(build_router(db.sessions, 'synthetic_test_bot'))
    return bot, dispatcher


def message_update(actor=10001, text='/menu', private=True):
    return Update(update_id=1, message=Message(
        message_id=1, date=datetime.now(timezone.utc), text=text,
        chat=Chat(id=actor if private else -10001, type='private' if private else 'supergroup'),
        from_user=TelegramUser(id=actor, is_bot=False, first_name='Тест'),
    ))


def callback_update(actor=10001, data='menu:access', private=True, inline=False):
    return Update(update_id=2, callback_query=CallbackQuery(
        id='synthetic_callback', from_user=TelegramUser(id=actor, is_bot=False, first_name='Тест'),
        chat_instance='synthetic_chat', data=data,
        message=None if inline else message_update(actor=actor, private=private).message,
        inline_message_id='synthetic_inline' if inline else None,
    ))


def sent_methods(bot):
    return [call.args[1] for call in bot.session.call_args_list]


@pytest.mark.parametrize('text', ['/start', '/menu', '/invite admin', '/revoke 1',
                                '/role 10001 admin', '/access 10001 off', 'текст'])
async def test_unknown_user_denied_for_every_command(telegram, text):
    bot, dispatcher = telegram
    await dispatcher.feed_update(bot, message_update(actor=99999, text=text))
    response = sent_methods(bot)[-1]
    assert isinstance(response, SendMessage)
    assert any(text in response.text for text in ('Доступ запрещён', 'Приглашение недействительно', 'Попроси руководителя'))
    assert response.reply_markup is None


@pytest.mark.parametrize('text', ['/start', '/menu', '/invite employee', '/role 10002 admin'])
async def test_group_messages_never_show_private_menu(telegram, text):
    bot, dispatcher = telegram
    await dispatcher.feed_update(bot, message_update(text=text, private=False))
    response = sent_methods(bot)[-1]
    assert 'Доступ запрещён' in response.text and response.reply_markup is None


@pytest.mark.parametrize('role', list(Role))
async def test_menu_by_role(db, telegram, role):
    await register(db, 10002, role)
    bot, dispatcher = telegram
    await dispatcher.feed_update(bot, message_update(actor=10002))
    response = sent_methods(bot)[-1]
    buttons = [button.callback_data for row in response.reply_markup.inline_keyboard for button in row]
    assert len(buttons) == (2 if role == Role.EMPLOYEE else 4)
    assert ('ux:settings::0' in buttons) == (role != Role.EMPLOYEE)
    assert ('emp:list:active:0' in buttons) == (role in {Role.ADMIN, Role.MANAGER})


@pytest.mark.parametrize('private,inline', [(False, False), (True, True)])
async def test_group_and_inline_callbacks_denied(telegram, private, inline):
    bot, dispatcher = telegram
    await dispatcher.feed_update(bot, callback_update(private=private, inline=inline))
    response = sent_methods(bot)[-1]
    assert isinstance(response, AnswerCallbackQuery) and response.show_alert
    assert 'Доступ запрещён' in response.text


async def test_stale_admin_callback_and_forged_target(db, telegram):
    await register(db, 10002, Role.ADMIN)
    await db.call('change_user', 10001, 10002, private=True, role=Role.EMPLOYEE)
    bot, dispatcher = telegram
    await dispatcher.feed_update(bot, callback_update(actor=10002))
    assert 'Доступ запрещён' in sent_methods(bot)[-1].text
    await dispatcher.feed_update(bot, callback_update(actor=10002, data='menu:access:10001'))
    assert 'Действие недоступно' in sent_methods(bot)[-1].text
    assert (await db.call('require', 10002, private=True)).role == Role.EMPLOYEE


async def test_start_redeems_and_disabled_menu_denied(db, telegram):
    _, token = await invite(db)
    bot, dispatcher = telegram
    await dispatcher.feed_update(bot, message_update(actor=10002, text=f'/start {token}'))
    assert 'Как тебя зовут' in sent_methods(bot)[-1].text
    await db.call('change_user', 10001, 10002, private=True, active=False)
    await dispatcher.feed_update(bot, callback_update(actor=10002, data='menu:home'))
    assert 'Доступ запрещён' in sent_methods(bot)[-1].text


async def test_admin_commands(db, telegram):
    bot, dispatcher = telegram
    await dispatcher.feed_update(bot, message_update(text='/invite manager 12'))
    response = sent_methods(bot)[-1]
    assert 'https://t.me/synthetic_test_bot?start=' in response.text
    token = response.text.split('?start=')[1].split()[0]
    await dispatcher.feed_update(bot, message_update(actor=10002, text=f'/start {token}'))
    assert (await db.call('require', 10002, private=True)).role == Role.MANAGER
    await dispatcher.feed_update(bot, message_update(text='/role 10002 employee'))
    assert (await db.call('require', 10002, private=True)).role == Role.EMPLOYEE
    await dispatcher.feed_update(bot, message_update(text='/access 10002 off'))
    assert 'Доступ обновлён' in sent_methods(bot)[-1].text
    await dispatcher.feed_update(bot, message_update(text='/access 10002 on'))
    assert (await db.call('require', 10002, private=True)).is_active
    invitation, token = await invite(db)
    await dispatcher.feed_update(bot, message_update(text=f'/revoke {invitation.id}'))
    await dispatcher.feed_update(bot, message_update(actor=10003, text=f'/start {token}'))
    assert 'Приглашение недействительно' in sent_methods(bot)[-1].text


async def test_group_start_does_not_consume_invitation(db, telegram):
    _, token = await invite(db)
    bot, dispatcher = telegram
    await dispatcher.feed_update(bot, message_update(actor=10002, text=f'/start {token}', private=False))
    assert 'Доступ запрещён' in sent_methods(bot)[-1].text
    await dispatcher.feed_update(bot, message_update(actor=10002, text=f'/start {token}'))
    assert 'Как тебя зовут' in sent_methods(bot)[-1].text


@pytest.mark.parametrize('text', ['/invite', '/invite owner', '/invite employee 999',
                                '/revoke invalid', '/role 10002 owner', '/access 10002 invalid'])
async def test_malformed_admin_commands(telegram, text):
    bot, dispatcher = telegram
    await dispatcher.feed_update(bot, message_update(text=text))
    assert 'Действие недоступно' in sent_methods(bot)[-1].text


async def confirm_dialog(bot, dispatcher, actor=10001):
    response = next(method for method in reversed(sent_methods(bot)) if getattr(method, 'reply_markup', None))
    data = next(button.callback_data for row in response.reply_markup.inline_keyboard
                for button in row if button.text == 'Сохранить')
    await dispatcher.feed_update(bot, callback_update(actor=actor, data=data))
