from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.models import Collection, NotificationLog, Role
from app.services.audit import AuditService
from app.services.notifications import NotificationWorker
from tests.test_access import register
from tests.test_employees import create as employee
from tests.test_notifications import NOW, Sender, logs, plan


async def setup_notifications(db, *, plan_now=True):
    organizer = await employee(db, birth_day=1, birth_month=6, telegram_id=10001)
    await register(db, 10002, Role.ADMIN)
    birthday = await employee(db, birth_day=2, birth_month=6, telegram_id=10002)
    await register(db, 10003)
    participant = await employee(db, birth_day=3, birth_month=6, telegram_id=10003)
    for actor in (10002, 10003):
        await db.reminders('started', actor, private=True)
    await db.reminders('group', 10001, -10001, True, [7, 3, 1, 0], True, private=True)
    identifier = await db.collections('create', 10001,
        {'title': 'Синтетический скрытый подарок', 'deadline': date(2099, 12, 20), 'fixed_amount': '10'},
        private=True, beneficiary_id=birthday.id)
    async with db.sessions.begin() as session:
        collection = await session.get(Collection, identifier)
        collection.opened_on, collection.deadline = NOW.date(), NOW.date() + timedelta(days=3)
        collection.created_at = NOW - timedelta(minutes=10)
    if plan_now:
        await plan(db)
    return identifier, organizer, birthday, participant


async def test_opening_and_deadline_merge_and_only_private_participant_receives(db):
    identifier, _, _, _ = await setup_notifications(db)
    await plan(db)
    rows = await logs(db)
    assert len(rows) == 3 and all(row.collection_id == identifier for row in rows)
    opening = next(row for row in rows if row.scheduled_day == NOW.date())
    assert set(opening.reasons) == {'opening', '3'}
    sender = Sender()
    worker = NotificationWorker(db.sessions, sender)
    assert await worker.run_one(NOW) and not await worker.run_one(NOW)
    assert [chat for chat, text in sender.calls] == [10003]
    assert '10.00 BYN' in sender.calls[0][1] and 'добровольное' in sender.calls[0][1]


@pytest.mark.parametrize('change', ['paid', 'excluded', 'opted_out', 'archive', 'closed', 'blocked', 'notifications_off'])
async def test_rechecks_contribution_and_privacy_before_actual_delivery(db, change):
    identifier, _, _, participant = await setup_notifications(db)
    if change == 'paid':
        await db.collections('record', 10001, identifier, participant.id, '10', 'payment', 'paid', private=True)
    elif change == 'excluded':
        await db.collections('set_member', 10001, identifier, participant.id, False, private=True)
    elif change == 'opted_out':
        await db.collections('participation', 10003, identifier, False, private=True)
    elif change == 'archive':
        await db.employees('set_active', 10001, participant.id, False, private=True)
    elif change == 'closed':
        await db.collections('transition', 10001, identifier, 'closed', private=True)
    elif change == 'blocked':
        await db.call('change_user', 10001, 10003, private=True, active=False)
    elif change == 'notifications_off':
        await db.reminders('personal', 10003, private=True, enabled=False)
    sender = Sender()
    assert await NotificationWorker(db.sessions, sender).run_one(NOW)
    assert sender.calls == []
    row = next(row for row in await logs(db) if row.scheduled_day == NOW.date())
    assert row.status == 'skipped'


async def test_partial_payment_reminder_shows_only_own_remaining(db):
    identifier, _, _, participant = await setup_notifications(db)
    await db.collections('record', 10001, identifier, participant.id, '3.25', 'payment', 'partial', private=True)
    sender = Sender()
    await NotificationWorker(db.sessions, sender).run_one(NOW)
    assert '3.25 BYN' in sender.calls[0][1] and '6.75 BYN' in sender.calls[0][1]
    assert 'Именинник' not in sender.calls[0][1]


async def test_birthday_cannot_see_own_collection_in_general_notification_or_audit_journal(db):
    identifier, _, _, _ = await setup_notifications(db)
    assert await db.reminders('journal', 10002, private=True) == []
    async with db.sessions() as session:
        rows = await AuditService(session).journal(10002, private=True)
        assert not any(row['entity'] == 'collection' for row in rows)
    await register(db, 10004, Role.ADMIN)
    assert await db.reminders('journal', 10004, private=True) == []
    assert len(await db.reminders('journal', 10001, private=True)) == 3


async def test_late_birthday_identity_change_suppresses_previously_planned_private_message(db):
    identifier, _, birthday, participant = await setup_notifications(db)
    await db.employees('update', 10001, birthday.id, {'telegram_id': None}, private=True)
    await db.employees('update', 10001, participant.id, {'telegram_id': None}, private=True)
    await db.employees('update', 10001, birthday.id, {'telegram_id': 10003}, private=True)
    await db.call('change_user', 10001, 10003, private=True, active=True)
    sender = Sender()
    await NotificationWorker(db.sessions, sender).run_one(NOW)
    assert sender.calls == []


async def test_manual_reminder_is_idempotent_private_and_freshly_authorized(db):
    identifier, _, _, _ = await setup_notifications(db, plan_now=False)
    await db.collections('remind', 10001, identifier, 'manual-message-1', private=True)
    await db.collections('remind', 10001, identifier, 'manual-message-1', private=True)
    rows = await logs(db)
    assert len(rows) == 1 and rows[0].kind == 'collection_manual'
    sender = Sender()
    await NotificationWorker(db.sessions, sender).run_one(rows[0].due_at)
    assert [chat for chat, _ in sender.calls] == [10003]


async def test_deadline_edit_invalidates_outdated_due_reminder(db):
    identifier, _, _, _ = await setup_notifications(db)
    # Opening is still valid, but the previously scheduled 1-day reminder is obsolete.
    await db.collections('update', 10001, identifier, {'deadline': date(2099, 12, 25)}, private=True)
    sender = Sender()
    worker = NotificationWorker(db.sessions, sender)
    await worker.run_one(NOW + timedelta(days=2))  # expired opening
    await worker.run_one(NOW + timedelta(days=2))  # old deadline - 1
    assert sender.calls == []
