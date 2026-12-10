from tests.test_handlers import confirm_dialog
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.models import Role, WishlistItem
from tests.test_access import register
from tests.test_handlers import callback_update, message_update, sent_methods, telegram
from tests.test_wishlists import setup


async def test_empty_own_list_and_crud_commands(db, telegram):
    owner, _ = await setup(db)
    bot, dispatcher = telegram
    await dispatcher.feed_update(bot, message_update(actor=10002, text='/wishlist'))
    assert 'Пожеланий пока нет' in sent_methods(bot)[-1].text
    await dispatcher.feed_update(bot, message_update(actor=10002,
        text='/wish_add предмет=Тестовая книга; ссылка=https://example.invalid/book; стоимость=25.50'))
    identifier = (await db.wishlists('list', 10002, private=True))['items'][0]['id']
    await dispatcher.feed_update(bot, message_update(actor=10003, text=f'/wish {identifier}'))
    response = sent_methods(bot)[-1]
    assert '25.50 BYN' in response.text and response.link_preview_options.is_disabled
    assert any(button.url == 'https://example.invalid/book' for row in response.reply_markup.inline_keyboard for button in row)
    assert not any((button.callback_data or '').startswith('wish:delete:')
                   for row in response.reply_markup.inline_keyboard for button in row)
    await dispatcher.feed_update(bot, message_update(actor=10002, text=f'/wish_edit {identifier} ссылка=; стоимость='))
    assert (await db.wishlists('get', 10002, identifier, private=True))['estimated_cost'] is None
    await dispatcher.feed_update(bot, message_update(actor=10002, text=f'/wish_delete {identifier}'))
    assert (await db.wishlists('list', 10002, private=True))['items'] == []


@pytest.mark.parametrize('text', ['/wishlist', '/wishlists', '/wish 1', '/wish_delete 1',
                                '/wish_edit 1 предмет=Подмена', '/wish_add предмет=Тест',
                                '/wish_add_for 1 предмет=Тест'])
@pytest.mark.parametrize('context', ['group', 'unknown'])
async def test_commands_require_private_authorized_user(telegram, text, context):
    bot, dispatcher = telegram
    await dispatcher.feed_update(bot, message_update(text=text, actor=99999 if context == 'unknown' else 10001,
                                                    private=context != 'group'))
    assert 'Доступ запрещён' in sent_methods(bot)[-1].text


@pytest.mark.parametrize('data', ['wish:own', 'wish:directory:0', 'wish:list:1:0', 'wish:card:1', 'wish:delete:1'])
async def test_callbacks_reject_groups(telegram, data):
    bot, dispatcher = telegram
    await dispatcher.feed_update(bot, callback_update(data=data, private=False))
    assert 'Доступ запрещён' in sent_methods(bot)[-1].text


async def test_foreign_callbacks_do_not_modify_items(db, telegram):
    owner, _ = await setup(db)
    identifier = await db.wishlists('create', 10002, {'title': 'Тест'}, private=True)
    bot, dispatcher = telegram
    for action in ('edit', 'delete'):
        await dispatcher.feed_update(bot, callback_update(actor=10003, data=f'wish:{action}:{identifier}'))
        assert 'Доступ запрещён' in sent_methods(bot)[-1].text
    await dispatcher.feed_update(bot, message_update(actor=10003, text=f'/wish_add_for {owner.id} предмет=Подмена'))
    assert 'Доступ запрещён' in sent_methods(bot)[-1].text
    assert (await db.wishlists('get', 10002, identifier, private=True))['title'] == 'Тест'


async def test_staff_commands_and_current_role_callbacks(db, telegram):
    owner, _ = await setup(db)
    await register(db, 10004, Role.MANAGER)
    bot, dispatcher = telegram
    await dispatcher.feed_update(bot, message_update(actor=10004,
        text=f'/wish_add_for {owner.id} предмет=Пожелание; стоимость=0'))
    identifier = (await db.wishlists('list', 10002, private=True))['items'][0]['id']
    await db.call('change_user', 10001, 10004, private=True, role=Role.EMPLOYEE)
    await dispatcher.feed_update(bot, callback_update(actor=10004, data=f'wish:delete:{identifier}'))
    assert 'Доступ запрещён' in sent_methods(bot)[-1].text
    await dispatcher.feed_update(bot, callback_update(actor=10002, data=f'wish:delete:{identifier}'))
    await confirm_dialog(bot, dispatcher, actor=10002)
    assert 'Пожелание удалено' in sent_methods(bot)[-1].text


async def test_directory_has_no_private_profile_fields(db, telegram):
    await setup(db)
    bot, dispatcher = telegram
    await dispatcher.feed_update(bot, message_update(actor=10003, text='/wishlists 1 Владелец'))
    response = sent_methods(bot)[-1]
    assert 'Владелец' in response.text and 'synthetic_private_comment' not in response.text
    assert 'Telegram' not in response.text and 'День рождения' not in response.text


async def test_unlinked_user_gets_clear_own_list_instruction(telegram):
    bot, dispatcher = telegram
    await dispatcher.feed_update(bot, message_update(text='/wishlist'))
    assert 'Карточка сотрудника не привязана' in sent_methods(bot)[-1].text


@pytest.mark.parametrize('text', ['/wish_add предмет=Тест; стоимость=-1', '/wish_add предмет=Тест; стоимость=NaN',
                                '/wish_add предмет=Тест; ссылка=javascript:alert(1)',
                                '/wish_add предмет=Тест; куплено=да', '/wish_add предмет=Тест; предмет=Другое',
                                '/wish_edit 1 employee_id=2', '/wishlist 1 0', '/wishlists 0'])
async def test_bad_input_and_purchase_notes_are_rejected(db, telegram, text):
    await setup(db)
    bot, dispatcher = telegram
    await dispatcher.feed_update(bot, message_update(actor=10002, text=text))
    assert any(value in sent_methods(bot)[-1].text for value in ('Действие недоступно', 'Доступ запрещён'))
    assert (await db.wishlists('list', 10002, private=True))['items'] == []
