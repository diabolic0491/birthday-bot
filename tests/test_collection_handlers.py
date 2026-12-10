import pytest
from app.models import Role
from tests.test_access import register
from tests.test_collections import setup
from tests.test_handlers import callback_update, message_update, sent_methods, telegram


@pytest.mark.parametrize('role', list(Role))
@pytest.mark.parametrize('command', ['collections', 'collection', 'collection_add', 'collection_edit',
    'collection_pay', 'collection_refund', 'collection_member', 'collection_optout', 'collection_join',
    'collection_close', 'collection_archive', 'collection_remind', 'collection_members', 'collection_history', 'collection_audit'])
async def test_retired_commands_all_roles_never_disclose_or_mutate(db, telegram, role, command):
    await register(db, 10004, role)
    identifier, _, _, _ = await setup(db)
    bot, dispatcher = telegram
    before = await db.historical_collections('report', 10001, identifier, private=True)
    await dispatcher.feed_update(bot, message_update(actor=10004, text=f'/{command} {identifier}'))
    assert 'Этот раздел больше недоступен' in sent_methods(bot)[-1].text
    after = await db.historical_collections('report', 10001, identifier, private=True)
    assert before['total'] == after['total'] == 0


@pytest.mark.parametrize('data', ['collect:card:1', 'collect:close:1', 'collect:join:1', 'collect:help',
    'ux:money:1:0', 'ux:known_money:1:0', 'ux:form:collection:0', 'ux:export_report:1:0', 'ux:export:collections:0'])
async def test_retired_callbacks_and_group_privacy(telegram, data):
    bot, dispatcher = telegram
    await dispatcher.feed_update(bot, callback_update(data=data))
    assert 'Этот раздел больше недоступен' in sent_methods(bot)[-1].text
    await dispatcher.feed_update(bot, callback_update(data=data, private=False))
    assert 'Доступ запрещён' in sent_methods(bot)[-1].text
