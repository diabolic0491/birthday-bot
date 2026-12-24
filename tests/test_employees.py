import asyncio
from datetime import date, timedelta

import pytest
from sqlalchemy import func, select, update

from app.models import Employee, EmployeeDeletion, Invitation, Role, User
from app.services.access import AccessDenied, InvalidAction, InvalidInvitation
from tests.test_access import invite, register


CARD = {'first_name': 'Тест', 'last_name': 'Примеров', 'birth_day': 29, 'birth_month': 2}


async def create(db, actor=10001, **changes):
    return await db.employees('create', actor, CARD | changes, private=True)


async def test_crud_search_archive_restore(db):
    employee = await create(db, patronymic='Тестович', department='Отдел примеров',
                            position='Тестировщик', comment='Только синтетические данные',
                            hired_on=date(2020, 1, 1))
    assert employee.version == 1 and employee.birth_year is None
    rows, total = await db.employees('search', 10001, private=True, query='примеров отдел')
    assert total == 1 and rows[0].id == employee.id
    changed = await db.employees('update', 10001, employee.id,
                                 {'first_name': 'Другой', 'comment': None}, private=True)
    assert changed.first_name == 'Другой' and changed.comment is None and changed.version == 2
    await db.employees('set_active', 10001, employee.id, False, private=True)
    assert (await db.employees('search', 10001, private=True))[1] == 0
    assert (await db.employees('search', 10001, private=True, status='archived'))[1] == 1
    assert not (await db.employees('get', 10001, employee.id, private=True)).is_active
    await db.employees('set_active', 10001, employee.id, True, private=True)
    assert (await db.employees('search', 10001, private=True))[1] == 1


@pytest.mark.parametrize('changes', [
    {'first_name': ''}, {'last_name': ' '}, {'first_name': None}, {'first_name': 'x' * 101},
    {'comment': 'x' * 1001}, {'last_name': 'Тест\x00'}, {'birth_day': 30},
    {'birth_year': 2025}, {'birth_year': 0}, {'birth_month': 13}, {'birth_day': True},
    {'hired_on': '2020-01-01'}, {'role': 'admin'}, {'is_active': False}, {'version': 7},
])
async def test_validation_is_in_service(db, changes):
    with pytest.raises(InvalidAction):
        await create(db, **changes)
    assert (await db.employees('search', 10001, private=True))[1] == 0


async def test_edit_validates_resulting_birthday_and_rolls_back(db):
    employee = await create(db, birth_year=2024)
    with pytest.raises(InvalidAction):
        await db.employees('update', 10001, employee.id, {'birth_year': 2025}, private=True)
    assert (await db.employees('get', 10001, employee.id, private=True)).birth_year == 2024


@pytest.mark.parametrize('actor', [10002, 99999])
async def test_every_employee_action_checks_access(db, actor):
    await register(db, 10002)
    employee = await create(db)
    _, token = await db.employees('request_delete', 10001, employee.id, private=True)
    for method, args, kwargs in [
        ('create', (CARD,), {}), ('update', (employee.id, {'comment': 'Тест'}), {}),
        ('get', (employee.id,), {}), ('telegram_id', (employee.id,), {}), ('search', (), {}),
        ('set_active', (employee.id, False), {}), ('request_delete', (employee.id,), {}),
        ('confirm_delete', (token,), {}), ('confirm_delete', (token,), {'cancel': True}),
    ]:
        with pytest.raises(AccessDenied):
            await db.employees(method, actor, *args, private=True, **kwargs)


async def test_manager_can_manage_cards_but_not_access_or_delete(db):
    await register(db, 10002, Role.MANAGER)
    employee = await create(db, actor=10002)
    await db.employees('update', 10002, employee.id, {'department': 'Тестовый'}, private=True)
    await db.employees('set_active', 10002, employee.id, False, private=True)
    await db.employees('set_active', 10002, employee.id, True, private=True)
    with pytest.raises(AccessDenied):
        await db.employees('update', 10002, employee.id, {'telegram_id': None}, private=True)
    with pytest.raises(AccessDenied):
        await db.employees('request_delete', 10002, employee.id, private=True)


async def test_private_context_required(db):
    employee = await create(db)
    _, token = await db.employees('request_delete', 10001, employee.id, private=True)
    for method, args in [('create', (CARD,)), ('get', (employee.id,)), ('search', ()),
                         ('update', (employee.id, {'comment': 'Тест'})),
                         ('telegram_id', (employee.id,)), ('set_active', (employee.id, False)),
                         ('request_delete', (employee.id,)), ('confirm_delete', (token,))]:
        with pytest.raises(AccessDenied):
            await db.employees(method, 10001, *args, private=False)


async def test_archive_blocks_linked_user_and_restore_preserves_manual_block(db):
    await register(db, 10002)
    employee = await create(db, telegram_id=10002)
    await db.employees('set_active', 10001, employee.id, False, private=True)
    with pytest.raises(AccessDenied):
        await db.call('require', 10002, private=True)
    await db.employees('set_active', 10001, employee.id, True, private=True)
    assert (await db.call('require', 10002, private=True)).employee_id == employee.id
    await db.call('change_user', 10001, 10002, private=True, active=False)
    await db.employees('set_active', 10001, employee.id, False, private=True)
    await db.employees('set_active', 10001, employee.id, True, private=True)
    with pytest.raises(AccessDenied):
        await db.call('require', 10002, private=True)


async def test_link_does_not_create_users_or_move_existing_link(db):
    with pytest.raises(InvalidAction):
        await create(db, telegram_id=99999)
    await register(db, 10002)
    first = await create(db, telegram_id=10002)
    second = await create(db)
    with pytest.raises(InvalidAction):
        await db.employees('update', 10001, second.id, {'telegram_id': 10002}, private=True)
    await db.employees('update', 10001, first.id, {'telegram_id': None}, private=True)
    assert await db.employees('telegram_id', 10001, first.id, private=True) is None
    with pytest.raises(AccessDenied):
        await db.call('require', 10002, private=True)


async def test_last_admin_cannot_be_archived_unlinked_or_deleted(db):
    employee = await create(db, telegram_id=10001)
    for method, args in [('set_active', (employee.id, False)),
                         ('update', (employee.id, {'telegram_id': None})),
                         ('request_delete', (employee.id,))]:
        with pytest.raises(InvalidAction):
            await db.employees(method, 10001, *args, private=True)


async def test_manager_cannot_toggle_admin_card(db):
    await register(db, 10002, Role.MANAGER)
    await register(db, 10003, Role.ADMIN)
    employee = await create(db, telegram_id=10003)
    with pytest.raises(AccessDenied):
        await db.employees('set_active', 10002, employee.id, False, private=True)
    await db.employees('set_active', 10001, employee.id, False, private=True)
    with pytest.raises(AccessDenied):
        await db.employees('set_active', 10002, employee.id, True, private=True)


async def test_delete_disables_account_revokes_pending_and_preserves_history(db):
    employee = await create(db)
    await register(db, 10002, employee_id=employee.id)
    # A pending invitation for a card can predate registration by a different invite.
    other = await create(db)
    pending, token = await invite(db, employee_id=other.id)
    await register(db, 10003)
    await db.employees('update', 10001, other.id, {'telegram_id': 10003}, private=True)
    for card in [employee, other]:
        _, confirmation = await db.employees('request_delete', 10001, card.id, private=True)
        await db.employees('confirm_delete', 10001, confirmation, private=True)
        with pytest.raises(InvalidAction):
            await db.employees('get', 10001, card.id, private=True)
        with pytest.raises(InvalidAction):
            await db.employees('confirm_delete', 10001, confirmation, private=True)
    for actor in [10002, 10003]:
        with pytest.raises(AccessDenied):
            await db.call('require', actor, private=True)
    with pytest.raises(InvalidInvitation):
        await db.call('redeem', 10004, token, private=True)
    async with db.sessions() as session:
        invitation = await session.get(Invitation, pending.id)
        assert invitation.revoked_at is not None and invitation.employee_id is None
        used = await session.scalar(select(Invitation).where(Invitation.used_by_id.is_not(None)))
        assert used.used_at is not None and used.employee_id is None


@pytest.mark.parametrize('change', ['card', 'archive', 'role', 'expiry', 'actor', 'cancel'])
async def test_delete_confirmation_bound_to_actor_version_and_ttl(db, change):
    await register(db, 10002, Role.ADMIN)
    employee = await create(db, telegram_id=10002)
    _, token = await db.employees('request_delete', 10001, employee.id, private=True)
    actor = 10001
    if change == 'card':
        await db.employees('update', 10001, employee.id, {'comment': 'Новое'}, private=True)
    elif change == 'archive':
        await db.employees('set_active', 10001, employee.id, False, private=True)
    elif change == 'role':
        await db.call('change_user', 10001, 10002, private=True, role=Role.EMPLOYEE)
    elif change == 'expiry':
        async with db.sessions.begin() as session:
            await session.execute(update(EmployeeDeletion).values(expires_at=func.now() - timedelta(seconds=1)))
    elif change == 'actor':
        actor = 10002
    elif change == 'cancel':
        await db.employees('confirm_delete', 10001, token, private=True, cancel=True)
    with pytest.raises(InvalidAction):
        await db.employees('confirm_delete', actor, token, private=True)
    assert (await db.employees('get', 10001, employee.id, private=True)).id == employee.id


async def test_new_confirmation_replaces_old_and_redemption_invalidates_preview(db):
    employee = await create(db)
    _, old = await db.employees('request_delete', 10001, employee.id, private=True)
    _, current = await db.employees('request_delete', 10001, employee.id, private=True)
    with pytest.raises(InvalidAction):
        await db.employees('confirm_delete', 10001, old, private=True)
    await register(db, 10002, employee_id=employee.id)
    with pytest.raises(InvalidAction):
        await db.employees('confirm_delete', 10001, current, private=True)


async def test_concurrent_admin_archive_leaves_one_active_admin(db):
    await register(db, 10002, Role.ADMIN)
    first = await create(db, telegram_id=10001)
    second = await create(db, telegram_id=10002)
    results = await asyncio.gather(
        db.employees('set_active', 10001, first.id, False, private=True),
        db.employees('set_active', 10002, second.id, False, private=True), return_exceptions=True,
    )
    assert sum(isinstance(result, InvalidAction) for result in results) == 1
    async with db.sessions() as session:
        from app.repositories.access import AccessRepository
        assert await AccessRepository(session).active_admin_count() == 1


async def test_concurrent_deletion_is_one_time(db):
    employee = await create(db)
    _, token = await db.employees('request_delete', 10001, employee.id, private=True)
    results = await asyncio.gather(
        db.employees('confirm_delete', 10001, token, private=True),
        db.employees('confirm_delete', 10001, token, private=True), return_exceptions=True,
    )
    assert results.count(None) == 1
    assert sum(isinstance(result, InvalidAction) for result in results) == 1


async def test_search_pagination_and_literal_wildcards(db):
    for index in range(10):
        await create(db, first_name=f'Тест{index:02}')
    await create(db, last_name='Пример%_')
    page, total = await db.employees('search', 10001, private=True, query='тест')
    next_page, _ = await db.employees('search', 10001, private=True, query='тест', page=1)
    assert total == 11 and len(page) == 8 and len(next_page) == 3
    assert not {row.id for row in page} & {row.id for row in next_page}
    assert (await db.employees('search', 10001, private=True, query='%_'))[1] == 1
    assert (await db.employees('search', 10001, private=True, query="' OR 1=1 --"))[1] == 0
