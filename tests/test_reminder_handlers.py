from datetime import date

import pytest
from sqlalchemy import select

from app.models import RecipientChat, Role, User
from app.services.access import AccessDenied, InvalidAction
from tests.test_access import register
from tests.test_handlers import callback_update, message_update, sent_methods, telegram


@pytest.mark.parametrize('role', [Role.EMPLOYEE, Role.MANAGER])
async def test_all_settings_actions_require_admin_in_service(db, role):
    await register(db, 10002, role)
    for method, args, kwargs in [
        ('group', (-10001, True, [7], True), {}),
        ('configure', (), {}),
        ('configure', (), {'timezone': 'UTC'}),
        ('workday', (date(2026, 12, 9), False), {}),
        ('workdays', (2026,), {}),
        ('journal', (), {}), ('journal', (), {'recipients': True}),
    ]:
        with pytest.raises(AccessDenied):
            await db.reminders(method, 10002, *args, private=True, **kwargs)


async def test_service_privacy_for_every_action(db):
    for method, args, kwargs in [
        ('started', (), {}), ('personal', (), {}), ('personal', (), {'enabled': False}), ('calendar_config', (), {}),
        ('group', (-10001, True, [7], True), {}), ('configure', (), {}),
        ('workday', (date(2026, 12, 9), False), {}), ('workdays', (2026,), {}), ('journal', (), {}),
    ]:
        with pytest.raises(AccessDenied):
            await db.reminders(method, 10001, *args, private=False, **kwargs)


@pytest.mark.parametrize('text', ['/notifications', '/notify_config', '/notify_group -10001 on',
                                '/notify_recipients', '/notification_log', '/workdays',
                                '/workday 01.01.2027 off'])
@pytest.mark.parametrize('context', ['group', 'unknown'])
async def test_commands_deny_groups_and_unknown_users(telegram, text, context):
    bot, dispatcher = telegram
    await dispatcher.feed_update(bot, message_update(actor=99999 if context == 'unknown' else 10001,
                                                    text=text, private=context != 'group'))
    assert 'Доступ запрещён' in sent_methods(bot)[-1].text


@pytest.mark.parametrize('text', ['/notify_config UTC 10:00 mar1', '/notify_group -10001 on',
                                '/notify_recipients', '/notification_log', '/workdays 2026',
                                '/workday 01.01.2027 off'])
async def test_admin_commands_deny_employee(db, telegram, text):
    await register(db, 10002)
    bot, dispatcher = telegram
    await dispatcher.feed_update(bot, message_update(actor=10002, text=text))
    assert 'Доступ запрещён' in sent_methods(bot)[-1].text


async def test_personal_start_and_opt_out(db, telegram):
    bot, dispatcher = telegram
    await dispatcher.feed_update(bot, message_update(text='/notifications'))
    assert 'Действие недоступно' in sent_methods(bot)[-1].text
    await dispatcher.feed_update(bot, message_update(text='/start'))
    async with db.sessions() as session:
        user = await session.scalar(select(User).where(User.telegram_id == 10001))
        assert user.started_at is not None
        assert await session.scalar(select(RecipientChat).where(RecipientChat.user_id == user.id))
    await dispatcher.feed_update(bot, message_update(text='/notifications off 1,0 off'))
    assert 'выключены' in sent_methods(bot)[-1].text
    await dispatcher.feed_update(bot, message_update(text='/start'))
    recipient = await db.reminders('personal', 10001, private=True)
    assert not recipient.enabled and recipient.days == [1, 0] and not recipient.extra_workday
    await dispatcher.feed_update(bot, message_update(text='/notifications on 7,7,3 on'))
    assert (await db.reminders('personal', 10001, private=True)).days == [7, 3]


async def test_configuration_calendar_and_journal_commands(db, telegram):
    bot, dispatcher = telegram
    for command in ['/notify_config Europe/Minsk 10:15 mar1', '/notify_group -10001 on 7,1 off',
                    '/workday 01.01.2027 off', '/workday 02.01.2027 work']:
        await dispatcher.feed_update(bot, message_update(text=command))
        assert 'Действие недоступно' not in sent_methods(bot)[-1].text
    await dispatcher.feed_update(bot, message_update(text='/notify_config'))
    assert '10:15' in sent_methods(bot)[-1].text and '1 марта' in sent_methods(bot)[-1].text
    await dispatcher.feed_update(bot, message_update(text='/workdays 2027'))
    assert '01.01.2027 (пятница): выходной' in sent_methods(bot)[-1].text
    assert '02.01.2027 (суббота): рабочий' in sent_methods(bot)[-1].text
    await dispatcher.feed_update(bot, message_update(text='/workday 01.01.2027 reset'))
    assert len(await db.reminders('workdays', 10001, 2027, private=True)) == 1
    await dispatcher.feed_update(bot, message_update(text='/notify_recipients'))
    assert 'Получатели' in sent_methods(bot)[-1].text
    assert '-10001' not in sent_methods(bot)[-1].text
    await dispatcher.feed_update(bot, message_update(text='/notification_log'))
    assert 'Журнал отправок' in sent_methods(bot)[-1].text


@pytest.mark.parametrize('text', [
    '/notify_config Unknown/Invalid 09:00 feb28', '/notify_config Europe/Minsk 25:00 feb28',
    '/notify_config Europe/Minsk 09:60 feb28', '/notify_config Europe/Minsk 09:00 invalid',
    '/notify_config Europe/Minsk 9:0 feb28', '/notify_group 12345 on',
    '/notify_group -10001 on 2', '/notify_group -10001 bad',
    '/workday 31.02.2027 off', '/workday 01.01.2027 bad', '/workdays 2027 0',
    '/notification_log 0', '/notify_recipients 0',
])
async def test_invalid_settings_commands(telegram, text):
    bot, dispatcher = telegram
    await dispatcher.feed_update(bot, message_update(text=text))
    assert any(t in sent_methods(bot)[-1].text for t in ('Действие недоступно', 'Этот раздел больше недоступен'))


@pytest.mark.parametrize('private,inline', [(False, False), (True, True)])
async def test_notification_callback_privacy(telegram, private, inline):
    bot, dispatcher = telegram
    await dispatcher.feed_update(bot, callback_update(data='notify:menu', private=private, inline=inline))
    assert 'Доступ запрещён' in sent_methods(bot)[-1].text


async def test_settings_service_validation_and_calendar_pagination(db):
    for days in [[2], [True], ['7']]:
        with pytest.raises(AccessDenied):
            await db.reminders('group', 10001, -10001, True, days, True, private=True)
    for day in range(1, 24):
        await db.reminders('workday', 10001, date(2027, 1, day), False, private=True)
    first = await db.reminders('workdays', 10001, 2027, private=True)
    second = await db.reminders('workdays', 10001, 2027, private=True, page=1)
    assert len(first) == 20 and len(second) == 3


async def test_revoked_access_cannot_use_stale_notification_callback(db, telegram):
    await register(db, 10002)
    await db.call('change_user', 10001, 10002, private=True, active=False)
    bot, dispatcher = telegram
    await dispatcher.feed_update(bot, callback_update(actor=10002, data='notify:menu'))
    assert 'Доступ запрещён' in sent_methods(bot)[-1].text
