import asyncio
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import DBAPIError

from app.models import AuditLog, Collection, CollectionHiddenUser, CollectionParticipant, ContributionTransaction, Role
from app.services.access import AccessDenied, InvalidAction
from app.services.audit import AuditService
from app.services.collections import _HistoricalCollectionService as CollectionService, money
from tests.test_access import register
from tests.test_employees import create as employee


DATA = {'title': 'Синтетический подарок', 'deadline': date(2099, 12, 20),
        'fixed_amount': '10.00', 'target': '100.00'}


async def setup(db, role=Role.ADMIN):
    organizer = await employee(db, telegram_id=10001)
    await register(db, 10002, role)
    birthday = await employee(db, first_name='Именинник', telegram_id=10002)
    await register(db, 10003)
    participant = await employee(db, first_name='Участник', telegram_id=10003)
    identifier = await db.historical_collections('create', 10001, DATA, private=True, beneficiary_id=birthday.id)
    return identifier, organizer, birthday, participant


@pytest.mark.parametrize('value', [1, 0.1, True, None, '', 'NaN', 'sNaN', 'Infinity', '-1', '0.001',
                                 '1000000000000', '1e100', '1e-100'])
def test_money_rejects_non_decimal_or_unrepresentable_amounts(value):
    with pytest.raises(InvalidAction):
        money(value)


def test_money_is_exact():
    assert money('0.10') + money(Decimal('0.20')) == Decimal('0.30')
    assert money('999999999999.99') == Decimal('999999999999.99')
    assert money(None, optional=True) is None


async def test_exact_ledger_refunds_totals_cost_and_history(db):
    identifier, _, _, participant = await setup(db)
    await db.historical_collections('record', 10001, identifier, participant.id, '0.10', 'payment', 'first', private=True)
    await db.historical_collections('record', 10001, identifier, participant.id, '0.20', 'payment', 'second', private=True)
    assert (await db.historical_collections('report', 10003, identifier, private=True))['own']['paid'] == Decimal('0.30')
    await db.historical_collections('record', 10001, identifier, participant.id, '0.15', 'refund', 'refund', private=True)
    await db.historical_collections('update', 10001, identifier, {'gift_cost': '0.10'}, private=True)
    report = await db.historical_collections('report', 10001, identifier, private=True)
    assert report['total'] == Decimal('.15') and report['balance'] == Decimal('.05')
    assert report['remaining'] == Decimal('99.85')
    history = await db.historical_collections('history', 10003, identifier, private=True)
    assert [row.amount for row in history] == [Decimal('-.15'), Decimal('.20'), Decimal('.10')]
    assert all(row.author_id and row.created_at for row in history)
    with pytest.raises(InvalidAction):
        await db.historical_collections('record', 10001, identifier, participant.id, '.16', 'refund', 'too-much', private=True)
    assert len(await db.historical_collections('history', 10003, identifier, private=True)) == 3


@pytest.mark.parametrize('role', list(Role))
async def test_birthday_cannot_access_any_collection_path_even_privileged(db, role):
    identifier, _, birthday, participant = await setup(db, role)
    assert await db.historical_collections('list', 10002, private=True, status='all') == []
    for method, args, kwargs in [
        ('report', (identifier,), {}), ('update', (identifier, {'gift_cost': '1'}), {}),
        ('record', (identifier, participant.id, '1', 'payment', 'hidden'), {}),
        ('set_member', (identifier, birthday.id, True), {}), ('participation', (identifier, True), {}),
        ('transition', (identifier, 'closed'), {}), ('participants', (identifier,), {}),
        ('history', (identifier,), {}), ('history', (identifier,), {'audit_only': True}),
        ('remind', (identifier, 'hidden'), {}),
    ]:
        with pytest.raises(AccessDenied):
            await db.historical_collections(method, 10002, *args, private=True, **kwargs)
    if role == Role.ADMIN:
        async with db.sessions() as session:
            rows = await AuditService(session).journal(10002, private=True)
            assert not any(row['entity'] == 'collection' for row in rows)


async def test_responsible_birthday_is_replaced_and_cannot_create_for_self(db):
    _, _, birthday, _ = await setup(db)
    identifier = await db.historical_collections('create', 10001, DATA | {'responsible_telegram_id': 10002},
                                     private=True, beneficiary_id=birthday.id)
    assert (await db.historical_collections('report', 10001, identifier, private=True))['is_responsible']
    with pytest.raises(AccessDenied):
        await db.historical_collections('create', 10002, DATA, private=True, beneficiary_id=birthday.id)


async def test_individual_amounts_only_responsible_or_self(db):
    identifier, organizer, _, participant = await setup(db)
    await db.historical_collections('record', 10001, identifier, organizer.id, '4', 'payment', 'one', private=True)
    await db.historical_collections('record', 10001, identifier, participant.id, '3', 'payment', 'two', private=True)
    await register(db, 10004, Role.ADMIN)
    for actor in (10003, 10004):
        with pytest.raises(AccessDenied):
            await db.historical_collections('participants', actor, identifier, private=True)
        with pytest.raises(AccessDenied):
            await db.historical_collections('history', actor, identifier, private=True, audit_only=True)
    assert [row.amount for row in await db.historical_collections('history', 10003, identifier, private=True)] == [Decimal('3')]
    with pytest.raises(AccessDenied):
        await db.historical_collections('history', 10004, identifier, private=True)
    report = await db.historical_collections('report', 10004, identifier, private=True)
    assert report['total'] == Decimal('7') and report['own'] is None and 'participants' not in report
    async with db.sessions() as session:
        rows = await AuditService(session).journal(10004, private=True)
        assert all('details' not in row for row in rows)
        assert not any(row['entity'] == 'contribution' for row in rows)


async def test_voluntary_optout_cannot_be_undone_by_staff_inclusion(db):
    identifier, _, _, participant = await setup(db)
    await db.historical_collections('participation', 10003, identifier, False, private=True)
    await db.historical_collections('set_member', 10001, identifier, participant.id, False, private=True)
    await db.historical_collections('set_member', 10001, identifier, participant.id, True, private=True)
    assert (await db.historical_collections('report', 10003, identifier, private=True))['own']['opted_out']
    with pytest.raises(InvalidAction):
        await db.historical_collections('record', 10001, identifier, participant.id, '1', 'payment', 'optedout', private=True)
    await db.historical_collections('participation', 10003, identifier, True, private=True)
    await db.historical_collections('record', 10001, identifier, participant.id, '1', 'payment', 'joined', private=True)
    await db.historical_collections('participation', 10003, identifier, False, private=True)
    assert (await db.historical_collections('report', 10003, identifier, private=True))['own']['paid'] == Decimal('1')


async def test_default_members_exclude_archived_and_birthday(db):
    archived = await employee(db)
    await db.employees('set_active', 10001, archived.id, False, private=True)
    identifier, _, birthday, _ = await setup(db)
    members = await db.historical_collections('participants', 10001, identifier, private=True)
    assert not {archived.id, birthday.id} & {row['employee_id'] for row in members}
    with pytest.raises(InvalidAction):
        await db.historical_collections('set_member', 10001, identifier, archived.id, True, private=True)
    with pytest.raises(AccessDenied):
        await db.historical_collections('set_member', 10001, identifier, birthday.id, True, private=True)


async def test_money_idempotency_and_conflicting_replay(db):
    identifier, _, _, participant = await setup(db)
    await asyncio.gather(*[db.historical_collections('record', 10001, identifier, participant.id, '2.50', 'payment', 'same', private=True)
                           for _ in range(2)])
    assert (await db.historical_collections('report', 10003, identifier, private=True))['own']['paid'] == Decimal('2.50')
    with pytest.raises(InvalidAction):
        await db.historical_collections('record', 10001, identifier, participant.id, '3', 'payment', 'same', private=True)
    assert len(await db.historical_collections('history', 10001, identifier, private=True)) == 1


async def test_concurrent_refunds_never_make_balance_negative(db):
    identifier, _, _, participant = await setup(db)
    await db.historical_collections('record', 10001, identifier, participant.id, '10', 'payment', 'pay', private=True)
    results = await asyncio.gather(*[
        db.historical_collections('record', 10001, identifier, participant.id, '7', 'refund', key, private=True)
        for key in ('refund1', 'refund2')
    ], return_exceptions=True)
    assert sum(isinstance(result, InvalidAction) for result in results) == 1
    assert (await db.historical_collections('report', 10003, identifier, private=True))['own']['paid'] == Decimal('3')


async def test_money_and_audit_rollback_together(db):
    identifier, _, _, participant = await setup(db)
    async with db.sessions() as session:
        before = await session.scalar(select(func.count()).select_from(AuditLog))
    with pytest.raises(RuntimeError):
        async with db.sessions.begin() as session:
            await CollectionService(session).record(10001, identifier, participant.id, '2', 'payment', 'rollback', private=True)
            raise RuntimeError('synthetic rollback')
    assert (await db.historical_collections('report', 10003, identifier, private=True))['own']['paid'] == Decimal('0')
    async with db.sessions() as session:
        assert await session.scalar(select(func.count()).select_from(AuditLog)) == before


@pytest.mark.parametrize('model', [ContributionTransaction, AuditLog])
async def test_database_history_is_append_only(db, model):
    identifier, _, _, participant = await setup(db)
    await db.historical_collections('record', 10001, identifier, participant.id, '2', 'payment', 'immutable', private=True)
    with pytest.raises(DBAPIError):
        async with db.sessions.begin() as session:
            statement = update(model).values(amount=Decimal('99')) if model is ContributionTransaction else update(model).values(action='changed')
            await session.execute(statement)
    with pytest.raises(DBAPIError):
        async with db.sessions.begin() as session:
            await session.execute(delete(model))


async def test_close_refunds_and_archive_are_explicit(db):
    identifier, _, _, participant = await setup(db)
    await db.historical_collections('record', 10001, identifier, participant.id, '10', 'payment', 'pay', private=True)
    with pytest.raises(InvalidAction):
        await db.historical_collections('transition', 10001, identifier, 'archived', private=True)
    await db.historical_collections('transition', 10001, identifier, 'closed', private=True)
    await db.historical_collections('record', 10001, identifier, participant.id, '1', 'refund', 'refund', private=True)
    await db.historical_collections('update', 10001, identifier, {'gift_cost': '9'}, private=True)
    with pytest.raises(InvalidAction):
        await db.historical_collections('record', 10001, identifier, participant.id, '1', 'payment', 'late', private=True)
    await db.historical_collections('transition', 10001, identifier, 'archived', private=True)
    with pytest.raises(InvalidAction):
        await db.historical_collections('record', 10001, identifier, participant.id, '1', 'refund', 'archived', private=True)
    assert (await db.historical_collections('report', 10001, identifier, private=True))['balance'] == Decimal('0')


async def test_birthday_identity_survives_unlink_and_privileged_reenable(db):
    identifier, _, birthday, _ = await setup(db)
    await db.employees('update', 10001, birthday.id, {'telegram_id': None}, private=True)
    await db.call('change_user', 10001, 10002, private=True, active=True)
    assert await db.historical_collections('list', 10002, private=True, status='all') == []
    with pytest.raises(AccessDenied):
        await db.historical_collections('report', 10002, identifier, private=True)


async def test_late_binding_reassigns_responsible_and_freezes_birthday_deny(db):
    birthday = await employee(db)
    await register(db, 10002, Role.ADMIN)
    identifier = await db.historical_collections('create', 10001, DATA | {'responsible_telegram_id': 10002},
                                     private=True, beneficiary_id=birthday.id)
    await db.employees('update', 10001, birthday.id, {'telegram_id': 10002}, private=True)
    assert (await db.historical_collections('report', 10001, identifier, private=True))['is_responsible']
    with pytest.raises(AccessDenied):
        await db.historical_collections('report', 10002, identifier, private=True)
    await db.employees('update', 10001, birthday.id, {'telegram_id': None}, private=True)
    await db.call('change_user', 10001, 10002, private=True, active=True)
    assert await db.historical_collections('list', 10002, private=True) == []


async def test_late_invitation_identity_is_hidden(db):
    birthday = await employee(db)
    identifier = await db.historical_collections('create', 10001, DATA, private=True, beneficiary_id=birthday.id)
    await register(db, 10002, Role.ADMIN, employee_id=birthday.id)
    with pytest.raises(AccessDenied):
        await db.historical_collections('report', 10002, identifier, private=True)


async def test_financial_employee_references_cannot_be_deleted(db):
    _, _, birthday, participant = await setup(db)
    for record in (birthday, participant):
        with pytest.raises(InvalidAction):
            await db.employees('request_delete', 10001, record.id, private=True)


async def test_permissions_for_every_action_and_private_context(db):
    identifier, _, _, participant = await setup(db)
    writes = [('update', (identifier, {'gift_cost': '1'})),
              ('record', (identifier, participant.id, '1', 'payment', 'deny')),
              ('set_member', (identifier, participant.id, False)), ('transition', (identifier, 'closed')),
              ('remind', (identifier, 'deny'))]
    for method, args in writes:
        with pytest.raises(AccessDenied):
            await db.historical_collections(method, 10003, *args, private=True)
    all_actions = writes + [('create', (DATA,)), ('list', ()), ('report', (identifier,)),
                           ('participants', (identifier,)), ('history', (identifier,)),
                           ('participation', (identifier, False))]
    for method, args in all_actions:
        with pytest.raises(AccessDenied):
            await db.historical_collections(method, 10001, *args, private=False)
        with pytest.raises(AccessDenied):
            await db.historical_collections(method, 99999, *args, private=True)


async def test_database_rejects_participant_from_another_collection(db):
    identifier, _, _, participant = await setup(db)
    other = await db.historical_collections('create', 10001, DATA, private=True)
    async with db.sessions() as session:
        member = await session.scalar(select(CollectionParticipant).where(
            CollectionParticipant.collection_id == identifier, CollectionParticipant.employee_id == participant.id))
        report = await db.historical_collections('report', 10001, identifier, private=True)
        author_id = report['responsible_id']
    with pytest.raises(DBAPIError):
        async with db.sessions.begin() as session:
            session.add(ContributionTransaction(collection_id=other, participant_id=member.id, author_id=author_id,
                                                kind='payment', amount=Decimal('1'), operation_key='wrong-collection'))


async def test_database_rejects_numeric_nan(db):
    identifier, _, _, participant = await setup(db)
    async with db.sessions() as session:
        member = await session.scalar(select(CollectionParticipant).where(
            CollectionParticipant.collection_id == identifier, CollectionParticipant.employee_id == participant.id))
        collection = await session.get(Collection, identifier)
        author_id = collection.responsible_id
    with pytest.raises(DBAPIError):
        async with db.sessions.begin() as session:
            session.add(ContributionTransaction(collection_id=identifier, participant_id=member.id, author_id=author_id,
                                                kind='payment', amount=Decimal('NaN'), operation_key='nan'))
