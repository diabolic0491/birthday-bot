import asyncio
import hashlib
from datetime import timedelta

import pytest
from sqlalchemy import func, select, update

from app.models import Employee, Invitation, Role, User
from app.repositories.access import AccessRepository
from app.services.access import AccessDenied, InvalidAction, InvalidInvitation


async def invite(db, role=Role.EMPLOYEE, **kwargs):
    return await db.call('create_invitation', 10001, role, private=True, **kwargs)


async def register(db, telegram_id, role=Role.EMPLOYEE, **kwargs):
    invitation, token = await invite(db, role, **kwargs)
    return await db.call('redeem', telegram_id, token, private=True)


@pytest.mark.parametrize('role', list(Role))
async def test_invite_once_and_digest_only(db, role):
    invitation, token = await invite(db, role)
    assert invitation.token_digest == hashlib.sha256(token.encode()).hexdigest()
    assert token not in repr(invitation.__dict__)
    assert invitation.expires_at - invitation.created_at == timedelta(hours=24)
    user = await db.call('redeem', 10002, token, private=True)
    assert user.role == role
    assert (await db.call('require', 10002, private=True)).id == user.id
    with pytest.raises(InvalidInvitation):
        await db.call('redeem', 10003, token, private=True)


@pytest.mark.parametrize('state', ['expired', 'revoked', 'invalid', 'issuer_disabled', 'issuer_demoted'])
async def test_invalid_invitation(db, state):
    invitation, token = await invite(db)
    if state == 'revoked':
        await db.call('revoke_invitation', 10001, invitation.id, private=True)
    elif state == 'invalid':
        token = 'x' * 43
    else:
        async with db.sessions.begin() as session:
            if state == 'expired':
                await session.execute(update(Invitation).values(
                    created_at=func.now() - timedelta(hours=2),
                    expires_at=func.now() - timedelta(hours=1)))
            elif state == 'issuer_disabled':
                await session.execute(update(User).values(is_active=False))
            else:
                await session.execute(update(User).values(role=Role.MANAGER))
    with pytest.raises(InvalidInvitation):
        await db.call('redeem', 10002, token, private=True)
    async with db.sessions() as session:
        assert await session.scalar(select(func.count()).select_from(User)) == 1
        assert (await session.get(Invitation, invitation.id)).used_at is None


@pytest.mark.parametrize('hours', [0, -1, 169])
async def test_ttl_bounds(db, hours):
    with pytest.raises(InvalidAction):
        await invite(db, hours=hours)


async def test_concurrent_redemption(db):
    _, token = await invite(db)
    results = await asyncio.gather(
        db.call('redeem', 10002, token, private=True),
        db.call('redeem', 10003, token, private=True), return_exceptions=True,
    )
    assert sum(isinstance(result, User) for result in results) == 1
    assert sum(isinstance(result, InvalidInvitation) for result in results) == 1


async def test_concurrent_invitations_for_same_account(db):
    _, first = await invite(db)
    _, second = await invite(db)
    results = await asyncio.gather(
        db.call('redeem', 10002, first, private=True),
        db.call('redeem', 10002, second, private=True), return_exceptions=True,
    )
    assert sum(isinstance(result, User) for result in results) == 1
    assert sum(isinstance(result, InvalidInvitation) for result in results) == 1


@pytest.mark.parametrize('role', [Role.EMPLOYEE, Role.MANAGER])
async def test_permissions_for_every_admin_action(db, role):
    await register(db, 10002, role)
    invitation, _ = await invite(db)
    for method, args, kwargs in [
        ('create_invitation', (Role.ADMIN,), {}),
        ('revoke_invitation', (invitation.id,), {}),
        ('change_user', (10001,), {'role': Role.EMPLOYEE}),
        ('change_user', (10001,), {'active': False}),
    ]:
        with pytest.raises(AccessDenied):
            await db.call(method, 10002, *args, private=True, **kwargs)


async def test_unknown_disabled_and_non_private_denied(db):
    with pytest.raises(AccessDenied):
        await db.call('require', 99999, private=True)
    with pytest.raises(AccessDenied):
        await db.call('require', 10001, private=False)
    _, token = await invite(db)
    with pytest.raises(AccessDenied):
        await db.call('redeem', 10002, token, private=False)
    await db.call('redeem', 10002, token, private=True)
    await db.call('change_user', 10001, 10002, private=True, active=False)
    with pytest.raises(AccessDenied):
        await db.call('require', 10002, private=True)
    _, new_token = await invite(db, Role.ADMIN)
    with pytest.raises(InvalidInvitation):
        await db.call('redeem', 10002, new_token, private=True)


async def test_bootstrap_does_not_restore_revoked_role_or_access(db):
    await register(db, 10002, Role.ADMIN)
    await db.call('change_user', 10002, 10001, private=True, role=Role.EMPLOYEE, active=False)
    async with db.sessions.begin() as session:
        repo = AccessRepository(session)
        await repo.bootstrap([10001, 10001])
        user = await repo.user(10001)
        assert user.role == Role.EMPLOYEE and not user.is_active


async def test_last_admin_and_current_role(db):
    with pytest.raises(InvalidAction):
        await db.call('change_user', 10001, 10001, private=True, active=False)
    with pytest.raises(InvalidAction):
        await db.call('change_user', 10001, 10001, private=True, role=Role.MANAGER)
    await register(db, 10002, Role.ADMIN)
    await db.call('change_user', 10001, 10002, private=True, role=Role.MANAGER)
    with pytest.raises(AccessDenied):
        await db.call('create_invitation', 10002, Role.ADMIN, private=True)


async def test_concurrent_last_admin_protection(db):
    await register(db, 10002, Role.ADMIN)
    results = await asyncio.gather(
        db.call('change_user', 10001, 10001, private=True, role=Role.EMPLOYEE),
        db.call('change_user', 10002, 10002, private=True, role=Role.EMPLOYEE),
        return_exceptions=True,
    )
    assert sum(isinstance(result, InvalidAction) for result in results) == 1
    async with db.sessions() as session:
        assert await AccessRepository(session).active_admin_count() == 1


async def test_linked_employee_and_archive(db):
    async with db.sessions.begin() as session:
        employee = Employee(first_name='Тест', last_name='Примеров', birth_day=29, birth_month=2)
        session.add(employee)
        await session.flush()
        employee_id = employee.id
    user = await register(db, 10002, employee_id=employee_id)
    assert user.employee_id == employee_id
    with pytest.raises(InvalidAction):
        await invite(db, employee_id=employee_id)
    async with db.sessions.begin() as session:
        await session.execute(update(Employee).values(is_active=False))
    with pytest.raises(AccessDenied):
        await db.call('require', 10002, private=True)
    with pytest.raises(InvalidAction):
        await invite(db, employee_id=employee_id)


async def test_employee_archived_before_redemption(db):
    async with db.sessions.begin() as session:
        employee = Employee(first_name='Тест', last_name='Примеров', birth_day=1, birth_month=1)
        session.add(employee)
        await session.flush()
        employee_id = employee.id
    _, token = await invite(db, employee_id=employee_id)
    async with db.sessions.begin() as session:
        await session.execute(update(Employee).values(is_active=False))
    with pytest.raises(InvalidInvitation):
        await db.call('redeem', 10002, token, private=True)


async def test_transaction_rollback_keeps_invitation_available(db):
    invitation, token = await invite(db)
    with pytest.raises(RuntimeError):
        async with db.sessions.begin() as session:
            from app.services.access import AccessService
            await AccessService(AccessRepository(session)).redeem(10002, token, private=True)
            raise RuntimeError('synthetic rollback')
    assert (await db.call('redeem', 10003, token, private=True)).telegram_id == 10003


async def test_current_permissions_even_with_loaded_identity(db):
    from app.services.access import AccessService
    await register(db, 10002, Role.ADMIN)
    async with db.sessions.begin() as session:
        service = AccessService(AccessRepository(session))
        assert (await service.require(10002, private=True)).role == Role.ADMIN
        await db.call('change_user', 10001, 10002, private=True, role=Role.EMPLOYEE)
        with pytest.raises(AccessDenied):
            await service.require(10002, private=True, roles={Role.ADMIN})


async def test_archived_admin_can_be_demoted_without_losing_last_active_admin(db):
    async with db.sessions.begin() as session:
        employee = Employee(first_name='Тест', last_name='Примеров', birth_day=1, birth_month=1)
        session.add(employee)
        await session.flush()
        employee_id = employee.id
    await register(db, 10002, Role.ADMIN, employee_id=employee_id)
    async with db.sessions.begin() as session:
        await session.execute(update(Employee).values(is_active=False))
    await db.call('change_user', 10001, 10002, private=True, role=Role.EMPLOYEE)
    assert (await db.call('require', 10001, private=True)).role == Role.ADMIN


async def test_existing_account_cannot_escalate_via_new_invitation(db):
    await register(db, 10002)
    _, token = await invite(db, Role.ADMIN)
    with pytest.raises(InvalidInvitation):
        await db.call('redeem', 10002, token, private=True)
    assert (await db.call('require', 10002, private=True)).role == Role.EMPLOYEE
    assert (await db.call('redeem', 10003, token, private=True)).role == Role.ADMIN


async def test_revoke_racing_with_redemption_has_consistent_state(db):
    invitation, token = await invite(db)
    await asyncio.gather(
        db.call('redeem', 10002, token, private=True),
        db.call('revoke_invitation', 10001, invitation.id, private=True),
        return_exceptions=True,
    )
    async with db.sessions() as session:
        stored = await session.get(Invitation, invitation.id)
        assert (stored.used_at is None) != (stored.revoked_at is None)
        user = await AccessRepository(session).user(10002)
        assert (user is not None) == (stored.used_at is not None)
