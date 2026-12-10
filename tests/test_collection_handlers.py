from tests.test_handlers import confirm_dialog
from decimal import Decimal

import pytest

from app.services.access import AccessDenied
from tests.test_collections import setup
from tests.test_handlers import callback_update, message_update, sent_methods, telegram


async def test_card_commands_and_money_message_replay(db, telegram):
    identifier, _, _, participant = await setup(db)
    bot, dispatcher = telegram
    await dispatcher.feed_update(bot, message_update(text=f'/collection {identifier}'))
    assert 'Синтетический подарок' in sent_methods(bot)[-1].text
    payment = message_update(text=f'/collection_pay {identifier} {participant.id} 2.50')
    await dispatcher.feed_update(bot, payment)
    await dispatcher.feed_update(bot, payment)
    assert (await db.collections('report', 10003, identifier, private=True))['own']['paid'] == Decimal('2.50')
    await dispatcher.feed_update(bot, message_update(actor=10003, text=f'/collection_history {identifier}'))
    assert '2.50 BYN' in sent_methods(bot)[-1].text
    await dispatcher.feed_update(bot, message_update(actor=10003, text=f'/collection_optout {identifier}'))
    assert (await db.collections('report', 10003, identifier, private=True))['own']['opted_out']


async def test_create_and_edit_command(db, telegram):
    bot, dispatcher = telegram
    await dispatcher.feed_update(bot, message_update(text='/collection_add название=Тестовый сбор; срок=20.12.2099; взнос=; цель=50.25'))
    rows = await db.collections('list', 10001, private=True)
    assert len(rows) == 1
    identifier = rows[0]['id']
    await dispatcher.feed_update(bot, message_update(text=f'/collection_edit {identifier} подарок=10.05; название=Новый тест'))
    report = await db.collections('report', 10001, identifier, private=True)
    assert report['gift_cost'] == Decimal('10.05') and report['title'] == 'Новый тест'


@pytest.mark.parametrize('command', ['collection', 'collection_members', 'collection_history', 'collection_audit',
                                    'collection_close', 'collection_archive', 'collection_remind', 'collection_optout'])
async def test_birthday_commands_never_reveal_collection(db, telegram, command):
    identifier, _, _, _ = await setup(db)
    bot, dispatcher = telegram
    await dispatcher.feed_update(bot, message_update(actor=10002, text=f'/{command} {identifier}'))
    response = sent_methods(bot)[-1]
    assert 'Доступ запрещён' in response.text and 'Синтетический подарок' not in response.text


@pytest.mark.parametrize('data', ['collect:card:{id}', 'collect:close:{id}', 'collect:archive:{id}',
                                'collect:optout:{id}', 'collect:join:{id}'])
async def test_birthday_forged_callbacks_are_denied(db, telegram, data):
    identifier, _, _, _ = await setup(db)
    bot, dispatcher = telegram
    await dispatcher.feed_update(bot, callback_update(actor=10002, data=data.format(id=identifier)))
    assert 'Доступ запрещён' in sent_methods(bot)[-1].text


@pytest.mark.parametrize('text', ['/collections', '/collection 1', '/collection_pay 1 1 10', '/audit',
                                '/collection_add название=Тест; срок=20.12.2099'])
@pytest.mark.parametrize('context', ['group', 'unknown'])
async def test_all_collection_management_is_private_and_authorized(telegram, text, context):
    bot, dispatcher = telegram
    await dispatcher.feed_update(bot, message_update(text=text, actor=99999 if context == 'unknown' else 10001,
                                                    private=context != 'group'))
    assert 'Доступ запрещён' in sent_methods(bot)[-1].text


async def test_group_callback_never_gets_gift_details(db, telegram):
    identifier, _, _, _ = await setup(db)
    bot, dispatcher = telegram
    await dispatcher.feed_update(bot, callback_update(data=f'collect:card:{identifier}', private=False))
    assert 'Доступ запрещён' in sent_methods(bot)[-1].text


async def test_non_responsible_employee_does_not_get_other_amounts_or_audit(db, telegram):
    identifier, _, _, _ = await setup(db)
    bot, dispatcher = telegram
    for command in ('collection_members', 'collection_audit'):
        await dispatcher.feed_update(bot, message_update(actor=10003, text=f'/{command} {identifier}'))
        assert 'Доступ запрещён' in sent_methods(bot)[-1].text
    await dispatcher.feed_update(bot, message_update(actor=10002, text='/collections all'))
    assert 'Синтетический подарок' not in sent_methods(bot)[-1].text


async def test_state_buttons_and_optout_are_checked_in_services(db, telegram):
    identifier, _, _, _ = await setup(db)
    bot, dispatcher = telegram
    await dispatcher.feed_update(bot, callback_update(actor=10003, data=f'collect:close:{identifier}'))
    assert 'Доступ запрещён' in sent_methods(bot)[-1].text
    await dispatcher.feed_update(bot, callback_update(actor=10003, data=f'collect:optout:{identifier}'))
    await confirm_dialog(bot, dispatcher, actor=10003)
    assert 'выбор сохранён' in sent_methods(bot)[-1].text
    await dispatcher.feed_update(bot, callback_update(data=f'collect:close:{identifier}'))
    await confirm_dialog(bot, dispatcher, actor=10001)
    await dispatcher.feed_update(bot, callback_update(data=f'collect:archive:{identifier}'))
    await confirm_dialog(bot, dispatcher, actor=10001)
    assert (await db.collections('report', 10001, identifier, private=True))['status'] == 'archived'


@pytest.mark.parametrize('text', ['/collection_add название=Тест; срок=31.02.2099',
                                '/collection_add название=Тест; срок=20.12.2099; взнос=1.001',
                                '/collection_edit 1 beneficiary_id=1', '/collections invalid',
                                '/collections open 0', '/collection_pay 1 1 NaN'])
async def test_malformed_collection_commands_are_rejected(telegram, text):
    bot, dispatcher = telegram
    await dispatcher.feed_update(bot, message_update(text=text))
    assert any(value in sent_methods(bot)[-1].text for value in ('Действие недоступно', 'Доступ запрещён'))
