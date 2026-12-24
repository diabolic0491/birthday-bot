import asyncio
from datetime import date

import pytest
from sqlalchemy import func, select, update

from app.models import Employee, NotificationLog, RecipientChat, Role, User, WishlistItem
from app.services.access import AccessDenied, InvalidAction, InvalidInvitation, SectionUnavailable
from app.services.calendar import CalendarService
from app.services.collections import CollectionService
from app.services.excel import ExcelService
from app.services.profiles import ProfileService, parse_name
from tests.test_access import invite, register
from tests.test_dialogs import answer, click, last_view
from tests.test_employees import create
from tests.test_handlers import callback_update, message_update, sent_methods, telegram
from tests.test_notifications import NOW, Sender, logs, plan


async def profile(db, method, *args, **kwargs):
    async with db.sessions.begin() as session:
        return await getattr(ProfileService(session), method)(*args, **kwargs)


@pytest.mark.parametrize('payload', [None, 'used', 'expired', 'revoked', 'foreign', 'invalid'])
async def test_registered_start_ignores_every_old_payload_without_redeeming(db, payload):
    _, used = await invite(db)
    user = await db.call('enter_start', 10002, used, private=True)
    invitation, other = await invite(db, Role.ADMIN)
    if payload == 'revoked':
        await db.call('revoke_invitation', 10001, invitation.id, private=True)
    if payload == 'expired':
        from app.models import Invitation
        from datetime import timedelta
        async with db.sessions.begin() as session:
            row = await session.get(Invitation, invitation.id)
            row.created_at = NOW - timedelta(days=100)
            row.expires_at = NOW - timedelta(days=99)
    token = used if payload == 'used' else other if payload in {'expired', 'revoked', 'foreign'} else payload
    result = await db.call('enter_start', 10002, token, private=True)
    assert result.id == user.id and result.role == Role.EMPLOYEE and result.employee_id is None


async def test_start_does_not_restore_blocked_or_archived_identity(db):
    card = await create(db)
    await register(db, 10002, employee_id=card.id)
    await db.employees('set_active', 10001, card.id, False, private=True)
    with pytest.raises(AccessDenied):
        await db.call('enter_start', 10002, 'old', private=True)
    await db.employees('set_active', 10001, card.id, True, private=True)
    await db.call('change_user', 10001, 10002, active=False, private=True)
    with pytest.raises(AccessDenied):
        await db.call('enter_start', 10002, None, private=True)
    with pytest.raises(InvalidInvitation):
        await db.call('enter_start', 99999, None, private=True)


async def test_profile_atomic_creation_versions_and_staff_fields(db):
    await register(db, 10002)
    data = {'first_name': 'Анна Мария', 'last_name': 'Примерова Тест', 'birth_day': 29, 'birth_month': 2}
    results = await asyncio.gather(*(profile(db, 'save', 10002, data, private=True) for _ in range(2)), return_exceptions=True)
    assert sum(isinstance(row, dict) for row in results) == 1
    assert sum(isinstance(row, InvalidAction) for row in results) == 1
    own = await profile(db, 'get', 10002, private=True)
    assert own['first_name'] == 'Анна Мария'
    for key, value in {'department': 'x', 'telegram_id': 10001, 'is_active': False, 'role': 'admin'}.items():
        with pytest.raises(InvalidAction):
            await profile(db, 'save', 10002, {key: value}, private=True, expected_version=own['version'])
    updated = await profile(db, 'save', 10002, {'birth_day': 1}, private=True, expected_version=own['version'])
    assert updated['version'] > own['version']
    with pytest.raises(InvalidAction):
        await profile(db, 'save', 10002, data, private=True, expected_version=own['version'])
    async with db.sessions() as session:
        assert await session.scalar(select(func.count()).select_from(Employee)) == 1


def test_compound_name_explicit_separator_and_invalid_single_word():
    assert parse_name('Анна Мария / Примерова Тест') == {'first_name': 'Анна Мария', 'last_name': 'Примерова Тест'}
    with pytest.raises(InvalidAction):
        parse_name('Анна')


async def test_employee_cannot_read_foreign_wishes_directory_calendar_or_notifications(db):
    first, second = await create(db), await create(db)
    await register(db, 10002, employee_id=first.id)
    item = await db.wishlists('create', 10001, {'title': 'Личный подарок'}, employee_id=second.id, private=True)
    for method, args in [('get', (item,)), ('list', (second.id,)), ('directory', ())]:
        with pytest.raises(AccessDenied):
            await db.wishlists(method, 10002, *args, private=True)
    for method in ('personal', 'calendar_config'):
        with pytest.raises(AccessDenied):
            await db.reminders(method, 10002, private=True)
    async with db.sessions() as session:
        with pytest.raises(AccessDenied):
            await CalendarService(session).view(10002, private=True)


@pytest.mark.parametrize('role', list(Role))
async def test_all_runtime_finance_paths_retired(db, role):
    await register(db, 10002, role)
    async with db.sessions() as session:
        service = CollectionService(session)
        for method, args in [('create', ({},)), ('report', (1,)), ('list', ()), ('record', (1, 1, '1', 'payment', 'key')),
                             ('transition', (1, 'closed')), ('remind', (1, 'key')), ('history', (1,))]:
            with pytest.raises(SectionUnavailable):
                await getattr(service, method)(10002, *args, private=True)
        if role == Role.ADMIN:
            for kind in ('collections', 'report'):
                with pytest.raises(SectionUnavailable):
                    await ExcelService(session).export(10002, kind, private=True)


async def test_staff_requires_explicit_admin_assignment_and_role_revokes_it(db):
    await create(db, birth_day=16, birth_month=12)
    await register(db, 10002, Role.MANAGER)
    await register(db, 10003)
    assert await db.reminders('started', 10002, private=True) is None
    assert await db.reminders('started', 10003, private=True) is None
    assert await plan(db) == 0
    with pytest.raises(InvalidAction):
        await db.reminders('personal', 10002, enabled=True, private=True)
    with pytest.raises(AccessDenied):
        await db.reminders('assign', 10001, 10003, True, private=True)
    await db.reminders('assign', 10001, 10002, True, private=True)
    await plan(db)
    sender = Sender()
    from app.services.notifications import NotificationWorker
    await NotificationWorker(db.sessions, sender).run_one(NOW)
    assert [row[0] for row in sender.calls] == [10002]
    await db.call('change_user', 10001, 10002, role=Role.EMPLOYEE, private=True)
    await db.call('change_user', 10001, 10002, role=Role.MANAGER, private=True)
    async with db.sessions() as session:
        recipient = await session.scalar(select(RecipientChat).where(RecipientChat.chat_id == 10002))
        assert not recipient.authorized and not recipient.enabled
    assert all(row.status in {'skipped', 'sent'} for row in await logs(db))


async def test_single_polling_instance_per_bot_and_database(db):
    from app.instance import bot_instance
    async with bot_instance(db.engine, 123456):
        with pytest.raises(RuntimeError, match='Another bot instance'):
            async with bot_instance(db.engine, 123456):
                pytest.fail('must not acquire another lock')
    async with bot_instance(db.engine, 123456):
        pass


async def test_employee_onboarding_repeat_start_and_single_message_wish(db, telegram):
    _, token = await invite(db)
    bot, dispatcher = telegram
    await dispatcher.feed_update(bot, message_update(actor=10002, text=f'/start {token}'))
    assert 'Как тебя зовут' in last_view(bot).text
    await answer(bot, dispatcher, 'Анна / Примерова Тест', actor=10002)
    await dispatcher.feed_update(bot, message_update(actor=10002, text=f'/start {token}'))
    assert 'Как тебя зовут' in last_view(bot).text
    await answer(bot, dispatcher, 'Анна / Примерова Тест', actor=10002)
    await answer(bot, dispatcher, '29.02', actor=10002)
    await click(bot, dispatcher, 'Сохранить', actor=10002)
    await dispatcher.feed_update(bot, message_update(actor=10002, text=f'/start {token}'))
    view = last_view(bot)
    assert [b.text for row in view.reply_markup.inline_keyboard for b in row] == ['🎁 Мои пожелания', '👤 Мой профиль', 'Дни рождения']
    await dispatcher.feed_update(bot, callback_update(actor=10002, data='wish:own'))
    assert 'Пока нет пожеланий' in last_view(bot).text
    await click(bot, dispatcher, 'Добавить', actor=10002)
    update = message_update(actor=10002, text='Книгу или настольную игру')
    await dispatcher.feed_update(bot, update)
    await dispatcher.feed_update(bot, update)
    own = (await db.wishlists('list', 10002, private=True))['items']
    assert len(own) == 1 and own[0]['title'] == 'Книгу или настольную игру'
    assert own[0]['estimated_cost'] is None and own[0]['url'] is None


@pytest.mark.parametrize('data', ['wish:directory:0', 'ux:calendar::0', 'ux:summary::0', 'ux:settings::0',
                                  'notify:menu', 'ux:recipients::0', 'emp:list:active:0'])
async def test_employee_old_callbacks_deny_without_names(db, telegram, data):
    await register(db, 10002)
    await create(db, first_name='Секретное', last_name='Имя')
    bot, dispatcher = telegram
    await dispatcher.feed_update(bot, callback_update(actor=10002, data=data))
    text = sent_methods(bot)[-1].text
    assert 'Доступ запрещён' in text and 'Секретное' not in text


async def test_wish_message_key_is_durable_and_atomic_across_sessions(db):
    owner = await create(db)
    await register(db, 10002, employee_id=owner.id)
    results = await asyncio.gather(*(db.wishlists('create', 10002, {'title': 'Книга\nили игра'}, private=True,
                                                request_key='123456:10002:77') for _ in range(3)))
    assert len(set(results)) == 1
    assert len((await db.wishlists('list', 10002, private=True))['items']) == 1
    with pytest.raises(InvalidAction):
        await db.wishlists('create', 10002, {'title': 'x' * 201}, private=True)


@pytest.mark.parametrize('kind', ['birthday', 'event', 'monthly_summary'])
@pytest.mark.parametrize('recipient_kind', ['employee', 'group', 'unassigned_manager'])
async def test_restored_or_forged_old_recipient_fails_at_claim_and_prepare(db, kind, recipient_kind):
    from datetime import timedelta
    from app.services.notifications import NotificationWorker
    await register(db, 10002, Role.MANAGER if recipient_kind == 'unassigned_manager' else Role.EMPLOYEE)
    await db.reminders('started', 10002, private=True)
    async with db.sessions.begin() as session:
        admin = await session.scalar(select(User).where(User.telegram_id == 10001))
        actor = await session.scalar(select(User).where(User.telegram_id == 10002))
        recipient = RecipientChat(chat_id=-10001 if recipient_kind == 'group' else 10002,
            kind='group' if recipient_kind == 'group' else 'private',
            user_id=None if recipient_kind == 'group' else actor.id, approved_by_id=admin.id,
            enabled=True, authorized=recipient_kind != 'unassigned_manager')
        session.add(recipient)
        await session.flush()
        row = NotificationLog(event_key='synthetic_old', occurrence=NOW.date(), recipient_id=recipient.id,
            scheduled_day=NOW.date(), kind=kind, reasons=['0'], due_at=NOW,
            expires_at=NOW + timedelta(days=1), next_attempt_at=NOW, status='retry')
        session.add(row)
        await session.flush()
        assert (await NotificationWorker(db.sessions, Sender())._prepare(session, row, NOW))[0] is None
    worker = NotificationWorker(db.sessions, Sender())
    assert not await worker.run_one(NOW)
    assert (await logs(db))[0].status == 'skipped'


async def test_birthday_delivery_has_authorized_card_buttons(db):
    from tests.test_notifications import setup_due
    from app.services.notifications import NotificationWorker
    employee = await setup_due(db)
    keyboards = []
    async def send(chat_id, text, reply_markup=None):
        keyboards.append(reply_markup)
        return 1
    await NotificationWorker(db.sessions, send).run_one(NOW)
    assert {b.callback_data for row in keyboards[0].inline_keyboard for b in row} == {
        f'wish:list:{employee.id}:0', f'emp:card:{employee.id}'}


@pytest.mark.parametrize('screen', ['profile_name', 'profile_date'])
async def test_partial_profile_edit_without_card_cannot_create_invalid_draft(db, telegram, screen):
    await register(db, 10002)
    bot, dispatcher = telegram
    await dispatcher.feed_update(bot, callback_update(actor=10002, data=f'ux:{screen}::0'))
    state = dispatcher.fsm.get_context(bot=bot, chat_id=10002, user_id=10002)
    assert await state.get_state() is None
    assert await profile(db, 'get', 10002, private=True) is None


@pytest.mark.parametrize('flow', ['preferences', 'role_change'])
async def test_explicit_reenable_restores_only_future_unattempted_nonfinancial_jobs(db, flow):
    from datetime import timedelta
    from app.repositories.access import AccessRepository
    await register(db, 10002, Role.MANAGER)
    await db.reminders('started', 10002, private=True)
    recipient = await db.reminders('assign', 10001, 10002, True, private=True)
    async with db.sessions.begin() as session:
        now = await AccessRepository(session).now()
        for key, status, attempts, uncertain, delta, kind in [
            ('future', 'pending', 0, False, 3, 'birthday'),
            ('past', 'pending', 0, False, -1, 'birthday'),
            ('sent', 'sent', 1, False, 3, 'birthday'),
            ('attempted', 'retry', 1, True, 3, 'birthday'),
            ('money', 'pending', 0, False, 3, 'collection'),
        ]:
            due = now + timedelta(days=delta)
            session.add(NotificationLog(event_key=key, occurrence=due.date(), scheduled_day=due.date(),
                recipient_id=recipient.id, kind=kind, reasons=[], due_at=due,
                expires_at=due + timedelta(days=1), next_attempt_at=due,
                status=status, attempts=attempts, uncertain=uncertain))
    if flow == 'preferences':
        await db.reminders('personal', 10002, enabled=False, private=True)
    else:
        await db.call('change_user', 10001, 10002, role=Role.EMPLOYEE, private=True)
        await db.call('change_user', 10001, 10002, role=Role.MANAGER, private=True)
        await db.reminders('started', 10002, private=True)
        with pytest.raises(InvalidAction):
            await db.reminders('personal', 10002, enabled=True, private=True)
    before = {row.event_key: row.status for row in await logs(db)}
    assert before['future'] == 'skipped' and before['sent'] == 'sent'
    if flow == 'preferences':
        await db.reminders('personal', 10002, enabled=True, private=True)
    else:
        await db.reminders('assign', 10001, 10002, True, private=True)
    rows = {row.event_key: row for row in await logs(db)}
    assert rows['future'].status == 'pending'
    assert rows['sent'].status == 'sent'
    assert all(rows[key].status == 'skipped' for key in ('past', 'attempted', 'money'))
    assert rows['attempted'].uncertain


@pytest.mark.parametrize('screen', ['assign', 'assign_on', 'employee_more'])
@pytest.mark.parametrize('identifier', [-1, 2**64])
async def test_forged_entity_ids_rejected_before_postgres_cast(db, telegram, screen, identifier):
    bot, dispatcher = telegram
    await dispatcher.feed_update(bot, callback_update(data=f'ux:{screen}:{identifier}:0'))
    assert 'недоступно' in sent_methods(bot)[-1].text
    with pytest.raises(InvalidAction):
        await db.reminders('assign', 10001, identifier, True, private=True)
