from datetime import date, datetime, timezone

import pytest

from app.models import Role
from app.services.access import AccessDenied
from app.services.calendar import CalendarService
from tests.test_access import register
from tests.test_handlers import telegram, message_update, sent_methods
from tests.test_notifications import plan, logs, Sender
from app.services.notifications import NotificationWorker


async def call(db, method, *args, **kwargs):
    async with db.sessions.begin() as session:
        return await getattr(CalendarService(session), method)(*args, private=True, **kwargs)


async def test_events_crud_visibility_and_cancel(db):
    await register(db, 10002, Role.EMPLOYEE)
    identifier = await call(db, 'save', 10001, {'title': 'Тестовая встреча', 'starts_on': date(2027, 1, 1)})
    rows = await call(db, 'view', 10001, day=date(2027, 1, 1))
    assert rows[2] == 1
    with pytest.raises(AccessDenied):
        await call(db, 'save', 10002, {'title': 'Подмена'}, identifier=identifier)
    await call(db, 'save', 10001, {'title': 'Изменено'}, identifier=identifier)
    assert (await call(db, 'view', 10001, day=date(2027, 1, 1)))[3][0].title == 'Изменено'
    await call(db, 'cancel', 10001, identifier)
    assert (await call(db, 'view', 10001, day=date(2027, 1, 1)))[2] == 0


async def test_event_cancel_suppresses_durable_intent(db):
    await db.reminders('started', 10001, private=True)
    identifier = await call(db, 'save', 10001, {'title': 'Тест', 'starts_on': date(2026, 12, 9), 'days': [0]})
    now = datetime(2026, 12, 9, 6, tzinfo=timezone.utc)
    await plan(db, now)
    assert any(row.kind == 'event' for row in await logs(db))
    await call(db, 'cancel', 10001, identifier)
    sender = Sender()
    await NotificationWorker(db.sessions, sender).run_one(now)
    assert sender.calls == []


async def test_annual_leap_summary_and_dedup(db):
    await db.reminders('started', 10001, private=True)
    await call(db, 'save', 10001, {'title': 'Годовщина', 'starts_on': date(2024, 2, 29), 'annual': True})
    assert (await call(db, 'view', 10001, day=date(2027, 2, 1)))[3][0].day == date(2027, 2, 28)
    now = datetime(2027, 2, 1, 6, tzinfo=timezone.utc)
    await plan(db, now)
    await plan(db, now)
    assert len([r for r in await logs(db) if r.kind == 'monthly_summary']) == 1
    sender = Sender()
    await NotificationWorker(db.sessions, sender).run_one(now)
    assert 'Годовщина' in sender.calls[0][1]


async def test_recipient_filter(db):
    from app.services.access import InvalidAction
    await register(db, 10002, Role.MANAGER)
    await db.reminders('started', 10002, private=True)
    recipient = await db.reminders('assign', 10001, 10002, True, private=True)
    await call(db, 'save', 10001, {'title': 'Закрытая встреча', 'starts_on': date(2027, 1, 1),
                                  'recipients': [recipient.id]})
    assert (await call(db, 'view', 10002, day=date(2027, 1, 1)))[2] == 1
    await db.call('change_user', 10001, 10002, role=Role.EMPLOYEE, private=True)
    with pytest.raises(AccessDenied):
        await call(db, 'view', 10002, day=date(2027, 1, 1))
    with pytest.raises(InvalidAction):
        await call(db, 'save', 10001, {'title': 'Подмена', 'starts_on': date(2027, 1, 1), 'recipients': [recipient.id]})



@pytest.mark.parametrize('text', ['/calendar', '/upcoming', '/summary 01.2027', '/event_add название=Тест'])
async def test_group_denied(telegram, text):
    bot, dispatcher = telegram
    await dispatcher.feed_update(bot, message_update(text=text, private=False))
    assert 'Доступ запрещён' in sent_methods(bot)[-1].text


async def test_commands(db, telegram):
    bot, dispatcher = telegram
    await dispatcher.feed_update(bot, message_update(text='/event_add название=Встреча; дата=10.12.2099; время=15:30'))
    assert 'сохранено' in sent_methods(bot)[-1].text
    await dispatcher.feed_update(bot, message_update(text='/calendar 12.2099'))
    assert 'Встреча' in sent_methods(bot)[-1].text
