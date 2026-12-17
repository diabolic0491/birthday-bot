import hashlib
import re
import secrets
from datetime import timedelta

from app.models import Invitation, Role, User
from app.repositories.access import AccessRepository
from app.repositories.collections import audit


class AccessDenied(Exception):
    pass


class SectionUnavailable(AccessDenied):
    pass


class InvalidInvitation(Exception):
    pass


class InvalidAction(Exception):
    pass


class AccessService:
    """Caller owns the transaction; every public action validates fresh access."""

    def __init__(self, repository: AccessRepository):
        self.repo = repository

    async def require(self, telegram_id: int, *, private: bool, roles=None):
        if not private:
            raise AccessDenied
        user = await self.repo.user(telegram_id)
        if user is None or not user.is_active:
            raise AccessDenied
        if user.employee_id is not None:
            employee = await self.repo.employee(user.employee_id)
            if employee is None or not employee.is_active:
                raise AccessDenied
        if roles is not None and user.role not in roles:
            raise AccessDenied
        person=employee if user.employee_id is not None else None
        self.repo.session.info.setdefault('audit_actors',{}).setdefault(user.id,dict(
            name=(f'{person.first_name} {person.last_name}' if person else 'Аккаунт без профиля'),role=user.role.value))
        return user

    async def create_invitation(self, actor_id: int, role: Role, *, private: bool,
                                hours: int = 24, employee_id: int | None = None):
        await self.repo.lock_changes()
        actor = await self.require(actor_id, private=private, roles={Role.ADMIN})
        if not isinstance(role, Role) or not 1 <= hours <= 168:
            raise InvalidAction
        if employee_id is not None:
            employee = await self.repo.employee(employee_id)
            if employee is None or not employee.is_active or await self.repo.employee_user(employee_id):
                raise InvalidAction
        now = await self.repo.now()
        token = secrets.token_urlsafe(32)
        invitation = await self.repo.add(Invitation(
            token_digest=hashlib.sha256(token.encode()).hexdigest(), role=role,
            employee_id=employee_id, created_by_id=actor.id,
            created_at=now, expires_at=now + timedelta(hours=hours),
        ))
        audit(self.repo.session, actor.id, 'invitation', invitation.id, 'created', {'role': role.value})
        return invitation, token

    async def revoke_invitation(self, actor_id: int, invitation_id: int, *, private: bool):
        await self.repo.lock_changes()
        actor = await self.require(actor_id, private=private, roles={Role.ADMIN})
        invitation = await self.repo.invitation(invitation_id)
        if invitation is None or invitation.used_at is not None:
            raise InvalidAction
        if invitation.revoked_at is None:
            invitation.revoked_at = await self.repo.now()
            audit(self.repo.session, actor.id, 'invitation', invitation.id, 'revoked')
        await self.repo.session.flush()

    async def enter_start(self, telegram_id, token=None, *, private):
        if not private or telegram_id <= 0:
            raise AccessDenied
        await self.repo.lock_changes()
        if await self.repo.user(telegram_id) is not None:
            return await self.require(telegram_id, private=private)
        if not token:
            raise InvalidInvitation
        return await self.redeem(telegram_id, token, private=private)

    async def redeem(self, telegram_id: int, token: str, *, private: bool):
        if not private or telegram_id <= 0:
            raise AccessDenied
        if not re.fullmatch(r'[A-Za-z0-9_-]{43}', token):
            raise InvalidInvitation
        await self.repo.lock_changes()
        if await self.repo.user(telegram_id) is not None:
            # Invitations cannot replace a role, reactivate or relink an account.
            raise InvalidInvitation
        invitation = await self.repo.invitation_by_digest(hashlib.sha256(token.encode()).hexdigest())
        now = await self.repo.now()
        if (invitation is None or invitation.used_at is not None
                or invitation.revoked_at is not None or invitation.expires_at <= now):
            raise InvalidInvitation
        # An issuer who has lost admin access cannot grant access via old links.
        issuer = await self.repo.session.get(User, invitation.created_by_id, populate_existing=True)
        try:
            await self.require(issuer.telegram_id, private=True, roles={Role.ADMIN})
        except AccessDenied:
            raise InvalidInvitation from None
        if invitation.employee_id is not None:
            employee = await self.repo.employee(invitation.employee_id)
            if (employee is None or not employee.is_active
                    or await self.repo.employee_user(invitation.employee_id)):
                raise InvalidInvitation
        user = await self.repo.add(User(telegram_id=telegram_id, role=invitation.role,
                                        employee_id=invitation.employee_id))
        if invitation.employee_id is not None:
            employee.version += 1
            from app.services.collection_privacy import bind_beneficiary_identity
            await bind_beneficiary_identity(self.repo.session, employee.id, user.id)
        invitation.used_at = now
        invitation.used_by_id = user.id
        self.repo.session.info.setdefault('audit_actors',{})[user.id]=dict(name=(f'{employee.first_name} {employee.last_name}' if invitation.employee_id is not None else 'Аккаунт без профиля'),role=user.role.value)
        audit(self.repo.session, user.id, 'invitation', invitation.id, 'redeemed')
        await self.repo.session.flush()
        return user

    async def change_user(self, actor_id: int, target_id: int, *, private: bool,
                          role: Role | None = None, active: bool | None = None):
        await self.repo.lock_changes()
        actor = await self.require(actor_id, private=private, roles={Role.ADMIN})
        target = await self.repo.user(target_id)
        if target is None or (role is None and active is None):
            raise InvalidAction
        if role is not None and not isinstance(role, Role):
            raise InvalidAction
        employee = await self.repo.employee(target.employee_id) if target.employee_id is not None else None
        active_admin = (target.role == Role.ADMIN and target.is_active
                        and (target.employee_id is None or (employee is not None and employee.is_active)))
        removing_admin = active_admin and (
            (role is not None and role != Role.ADMIN) or active is False
        )
        if removing_admin and await self.repo.active_admin_count() <= 1:
            raise InvalidAction
        from app.audit import snapshot
        before=snapshot(target)
        target.access_epoch += 1
        if role is not None:
            target.role = role
        if active is not None:
            target.is_active = active
        if employee is not None:
            employee.version += 1
        audit(self.repo.session, actor.id, 'user', target.id, 'access_changed',
              {'role': target.role.value, 'active': target.is_active},before=before,object_name=(f'{employee.first_name} {employee.last_name}' if employee else None))
        await self.repo.session.flush()
        from app.repositories.notifications import NotificationRepository
        await NotificationRepository(self.repo.session).suppress_forbidden()
