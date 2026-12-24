import asyncio
from datetime import date, datetime, timedelta, timezone

import pytest
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramNetworkError, TelegramRetryAfter, TelegramServerError
from aiogram.methods import SendMessage
from sqlalchemy import select, update

from app.models import NotificationLog, RecipientChat, Role, User
from app.repositories.notifications import NotificationRepository
from app.services.access import AccessDenied, InvalidAction
from app.services.notifications import NotificationPlanner, NotificationWorker
from tests.test_access import register
from tests.test_employees import create


NOW = datetime(2026, 12, 9, 6, 0, tzinfo=timezone.utc)


class Sender:
    def __init__(self, failure=None):
        self.calls = []
        self.failure = failure

    async def __call__(self, chat_id, text, reply_markup=None):
        self.calls.append((chat_id, text))
        if self.failure:
            raise self.failure
        return 42


async def plan(db, now=NOW):
    async with db.sessions.begin() as session:
        return await NotificationPlanner(session).plan(now)


async def logs(db):
    async with db.sessions() as session:
        return list(await session.scalars(select(NotificationLog).order_by(NotificationLog.id)))


async def setup_due(db):
    employee = await create(db, birth_day=16, birth_month=12)
    await db.reminders('started', 10001, private=True)
    await plan(db)
    return employee


async def test_planner_persists_intents_and_deduplicates(db):
    await setup_due(db)
    await asyncio.gather(plan(db), plan(db))
    rows = await logs(db)
    assert len(rows) == 4
    assert {row.scheduled_day for row in rows} == {date(2026, 12, day) for day in [9, 13, 15, 16]}
    assert all(row.status == 'pending' for row in rows)


async def test_start_is_required_and_restart_preserves_preferences(db):
    await create(db, birth_day=16, birth_month=12)
    assert await plan(db) == 0
    await db.reminders('started', 10001, private=True)
    await db.reminders('personal', 10001, private=True, enabled=False, days=[1], extra=False)
    await db.reminders('started', 10001, private=True)
    recipient = await db.reminders('personal', 10001, private=True)
    assert not recipient.enabled and recipient.days == [1] and not recipient.extra_workday
    assert await plan(db) == 0


async def test_intent_committed_before_send_and_terminal_status_not_reset(db):
    await setup_due(db)
    calls = []
    async def send(chat_id, text, reply_markup=None):
        row = (await logs(db))[0]
        assert row.status == 'sending' and row.attempts == 1 and row.claim_token
        assert chat_id == 10001 and '16.12.2026 (среда)' in text
        calls.append(text)
        return 77
    worker = NotificationWorker(db.sessions, send)
    assert await worker.run_one(NOW)
    assert not await worker.run_one(NOW)
    await plan(db)
    row = (await logs(db))[0]
    assert row.status == 'sent' and row.telegram_message_id == 77 and row.sent_at == NOW
    assert len(calls) == 1


async def test_merged_workday_reminder_sends_one_message(db):
    await create(db, birth_day=12, birth_month=12)
    await db.reminders('started', 10001, private=True)
    friday = datetime(2026, 12, 11, 6, tzinfo=timezone.utc)
    await plan(db, friday)
    sender = Sender()
    worker = NotificationWorker(db.sessions, sender)
    assert await worker.run_one(friday)
    assert not await worker.run_one(friday)
    assert len(sender.calls) == 1
    assert 'за 1 день' in sender.calls[0][1] and 'последний рабочий' in sender.calls[0][1]


@pytest.mark.parametrize('change', ['archive', 'blocked', 'birthday', 'disabled', 'days', 'deleted', 'expired'])
async def test_revalidates_current_state_and_never_sends_stale_jobs(db, change):
    employee = await setup_due(db)
    now = NOW
    if change == 'archive':
        await db.employees('set_active', 10001, employee.id, False, private=True)
    elif change == 'blocked':
        await register(db, 10002, Role.ADMIN)
        await db.call('change_user', 10002, 10001, private=True, active=False)
    elif change == 'birthday':
        await db.employees('update', 10001, employee.id, {'birth_day': 17}, private=True)
    elif change == 'disabled':
        await db.reminders('personal', 10001, private=True, enabled=False, days=[7])
    elif change == 'days':
        await db.reminders('personal', 10001, private=True, enabled=True, days=[0], extra=False)
    elif change == 'deleted':
        _, token = await db.employees('request_delete', 10001, employee.id, private=True)
        await db.employees('confirm_delete', 10001, token, private=True)
    elif change == 'expired':
        now = NOW + timedelta(days=1)
    sender = Sender()
    await NotificationWorker(db.sessions, sender).run_one(now)
    assert sender.calls == []
    assert (await logs(db))[0].status == 'skipped'


async def test_before_nine_and_same_day_downtime(db):
    await setup_due(db)
    sender = Sender()
    worker = NotificationWorker(db.sessions, sender)
    assert not await worker.run_one(NOW - timedelta(seconds=1))
    assert await worker.run_one(NOW + timedelta(hours=5))
    assert len(sender.calls) == 1


@pytest.mark.parametrize('failure,code,uncertain,delay', [
    (TelegramRetryAfter(method=SendMessage(chat_id=1, text='test'), message='synthetic', retry_after=90), 'rate_limited', False, 90),
    (TelegramNetworkError(method=SendMessage(chat_id=1, text='test'), message='synthetic_secret'), 'delivery_uncertain', True, 30),
    (TelegramServerError(method=SendMessage(chat_id=1, text='test'), message='synthetic_secret'), 'delivery_uncertain', True, 30),
    (TimeoutError('synthetic_secret'), 'delivery_uncertain', True, 30),
])
async def test_retry_backoff_and_uncertainty_are_durable(db, failure, code, uncertain, delay):
    await setup_due(db)
    failed = Sender(failure)
    assert await NotificationWorker(db.sessions, failed).run_one(NOW)
    row = (await logs(db))[0]
    assert row.status == 'retry' and row.last_error == code and row.uncertain == uncertain
    assert row.next_attempt_at == NOW + timedelta(seconds=delay)
    await plan(db)  # Replanning must not erase the retry delay or attempt count.
    assert (await logs(db))[0].next_attempt_at == row.next_attempt_at
    sender = Sender()
    restarted = NotificationWorker(db.sessions, sender)
    assert not await restarted.run_one(NOW + timedelta(seconds=delay - 1))
    assert await restarted.run_one(NOW + timedelta(seconds=delay))
    assert (await logs(db))[0].status == 'sent' and (await logs(db))[0].uncertain == uncertain


@pytest.mark.parametrize('failure', [
    TelegramForbiddenError(method=SendMessage(chat_id=1, text='test'), message='synthetic_secret'),
    TelegramBadRequest(method=SendMessage(chat_id=1, text='test'), message='synthetic_secret'),
    RuntimeError('synthetic_secret'),
])
async def test_permanent_failure_is_sanitized_and_not_retried(db, failure):
    await setup_due(db)
    sender = Sender(failure)
    worker = NotificationWorker(db.sessions, sender)
    await worker.run_one(NOW)
    assert not await worker.run_one(NOW + timedelta(minutes=5))
    row = (await logs(db))[0]
    assert row.status == 'failed' and 'synthetic_secret' not in row.last_error


async def test_expired_sending_lease_is_recovered_and_fenced(db):
    await setup_due(db)
    async with db.sessions.begin() as session:
        row_id, old_token = await NotificationRepository(session).claim(NOW)
    async with db.sessions.begin() as session:
        same_id, new_token = await NotificationRepository(session).claim(NOW + timedelta(seconds=121))
        assert row_id == same_id and old_token != new_token
    async with db.sessions.begin() as session:
        assert not await NotificationRepository(session).finish(row_id, old_token, status='sent')
    sender = Sender()
    assert await NotificationWorker(db.sessions, sender).run_one(NOW + timedelta(seconds=242))
    row = (await logs(db))[0]
    assert row.status == 'sent' and row.uncertain and row.attempts == 3


async def test_two_workers_do_not_claim_same_active_delivery(db):
    await setup_due(db)
    entered, release = asyncio.Event(), asyncio.Event()
    calls = []
    async def send(chat_id, text, reply_markup=None):
        calls.append(chat_id)
        entered.set()
        await release.wait()
        return 42
    first = asyncio.create_task(NotificationWorker(db.sessions, send).run_one(NOW))
    await asyncio.wait_for(entered.wait(), 5)
    try:
        assert not await NotificationWorker(db.sessions, send).run_one(NOW)
    finally:
        release.set()
        await first
    assert calls == [10001]


async def test_cancellation_after_claim_survives_restart(db):
    await setup_due(db)
    async def cancelled(chat_id, text, reply_markup=None):
        raise asyncio.CancelledError
    with pytest.raises(asyncio.CancelledError):
        await NotificationWorker(db.sessions, cancelled).run_one(NOW)
    assert (await logs(db))[0].status == 'sending'
    sender = Sender()
    await NotificationWorker(db.sessions, sender).run_one(NOW + timedelta(seconds=121))
    assert len(sender.calls) == 1 and (await logs(db))[0].uncertain


async def test_retry_limit(db):
    await setup_due(db)
    async with db.sessions.begin() as session:
        await session.execute(update(NotificationLog).where(NotificationLog.scheduled_day == NOW.date()).values(attempts=7))
    await NotificationWorker(db.sessions, Sender(TimeoutError())).run_one(NOW)
    row = (await logs(db))[0]
    assert row.attempts == 8 and row.status == 'failed' and row.last_error == 'attempts_exhausted'


async def test_time_change_rechecks_due_time_without_early_send(db):
    await setup_due(db)
    await db.reminders('configure', 10001, private=True, timezone='Europe/Minsk', hour=10)
    sender = Sender()
    worker = NotificationWorker(db.sessions, sender)
    await worker.run_one(NOW)
    assert sender.calls == [] and (await logs(db))[0].status == 'retry'
    await worker.run_one(NOW + timedelta(hours=1))
    assert len(sender.calls) == 1


async def test_group_allowlist_and_grantor_role_are_checked(db):
    await create(db, birth_day=16, birth_month=12, comment='synthetic_private')
    from app.services.access import SectionUnavailable
    with pytest.raises(SectionUnavailable):
        await db.reminders('group', 10001, -10001, True, [7], False, private=True)
    async with db.sessions.begin() as session:
        admin = await session.scalar(select(User).where(User.telegram_id == 10001))
        session.add(RecipientChat(chat_id=-10001, kind='group', approved_by_id=admin.id, enabled=True, authorized=True))
    assert await plan(db) == 0
    sender = Sender()
    assert not await NotificationWorker(db.sessions, sender).run_one(NOW)
    assert sender.calls == []



async def test_group_payload_excludes_private_fields(db):
    await create(db, birth_day=16, birth_month=12, comment='synthetic_private')
    from app.services.access import SectionUnavailable
    with pytest.raises(SectionUnavailable):
        await db.reminders('group', 10001, -10001, True, [7], False, private=True)
    async with db.sessions.begin() as session:
        admin = await session.scalar(select(User).where(User.telegram_id == 10001))
        session.add(RecipientChat(chat_id=-10001, kind='group', approved_by_id=admin.id, enabled=True, authorized=True))
    assert await plan(db) == 0
    sender = Sender()
    assert not await NotificationWorker(db.sessions, sender).run_one(NOW)
    assert sender.calls == []



async def test_linked_recipient_archive_blocks_delivery(db):
    employee = await setup_due(db)
    recipient_employee = await create(db, birth_day=1, birth_month=1, telegram_id=10001)
    await register(db, 10002, Role.ADMIN)
    await db.employees('set_active', 10002, recipient_employee.id, False, private=True)
    sender = Sender()
    await NotificationWorker(db.sessions, sender).run_one(NOW)
    assert sender.calls == []


async def test_notification_history_survives_employee_deletion(db):
    employee = await setup_due(db)
    await NotificationWorker(db.sessions, Sender()).run_one(NOW)
    _, token = await db.employees('request_delete', 10001, employee.id, private=True)
    await db.employees('confirm_delete', 10001, token, private=True)
    rows = await logs(db)
    assert rows[0].status == 'sent' and rows[0].employee_id is None
    sender = Sender()
    await NotificationWorker(db.sessions, sender).run_one(NOW + timedelta(days=4))
    assert sender.calls == []


async def test_new_year_and_leap_policy_are_used_by_planner(db):
    await db.reminders('started', 10001, private=True)
    await create(db, birth_day=1, birth_month=1)
    await plan(db, datetime(2026, 12, 25, 6, tzinfo=timezone.utc))
    assert any(row.occurrence == date(2027, 1, 1) and row.scheduled_day == date(2026, 12, 25)
               for row in await logs(db))
    await create(db, birth_day=29, birth_month=2)
    await db.reminders('configure', 10001, private=True, timezone='Europe/Minsk', policy='mar1')
    await plan(db, datetime(2027, 2, 22, 6, tzinfo=timezone.utc))
    assert any(row.occurrence == date(2027, 3, 1) and row.scheduled_day == date(2027, 2, 22)
               for row in await logs(db))


async def test_changed_holiday_calendar_is_checked_before_send(db):
    await create(db, birth_day=13, birth_month=12)  # Sunday, extra reminder on Friday.
    await db.reminders('started', 10001, private=True)
    await db.reminders('personal', 10001, private=True, enabled=True, days=[0], extra=True)
    friday = datetime(2026, 12, 11, 6, tzinfo=timezone.utc)
    await plan(db, friday)
    await db.reminders('workday', 10001, date(2026, 12, 12), True, private=True)
    sender = Sender()
    await NotificationWorker(db.sessions, sender).run_one(friday)
    friday_row = next(row for row in await logs(db) if row.scheduled_day == friday.date())
    assert sender.calls == [] and friday_row.last_error == 'schedule_changed'


async def test_settings_change_can_move_pending_intent_earlier(db):
    await setup_due(db)
    await db.reminders('configure', 10001, private=True, timezone='Europe/Minsk', hour=8)
    await plan(db)
    sender = Sender()
    assert await NotificationWorker(db.sessions, sender).run_one(NOW - timedelta(hours=1))
    assert len(sender.calls) == 1
