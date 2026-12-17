from app.audit import snapshot
import hashlib
import re
import secrets
from datetime import date, timedelta
from sqlalchemy import select

from app.models import Collection, CollectionParticipant, Employee, EmployeeDeletion, Role
from app.repositories.collections import audit
from app.repositories.access import AccessRepository
from app.repositories.employees import EmployeeRepository
from app.services.access import AccessDenied, AccessService, InvalidAction


MANAGERS = {Role.ADMIN, Role.MANAGER}
PAGE_SIZE = 8
FIELDS = {'first_name', 'last_name', 'patronymic', 'birth_day', 'birth_month',
          'birth_year', 'department', 'position', 'hired_on', 'comment', 'telegram_id'}


class EmployeeService:
    def __init__(self, session):
        self.session = session
        self.repo = EmployeeRepository(session)
        self.access_repo = AccessRepository(session)
        self.access = AccessService(self.access_repo)

    async def _authorize(self, actor_id, private, *, write=False, admin=False):
        if write:
            await self.access_repo.lock_changes()
        return await self.access.require(actor_id, private=private,
                                         roles={Role.ADMIN} if admin else MANAGERS)

    async def _get(self, employee_id):
        if type(employee_id) is not int or not 0 < employee_id < 2**31:
            raise InvalidAction
        employee = await self.repo.get(employee_id)
        if employee is None:
            raise InvalidAction
        return employee

    def _validate(self, data, employee=None):
        if not data or data.keys() - FIELDS:
            raise InvalidAction
        values = {key: getattr(employee, key) for key in FIELDS - {'telegram_id'}} if employee else {}
        values.update({key: value for key, value in data.items() if key != 'telegram_id'})
        for field, limit in [('first_name', 100), ('last_name', 100), ('patronymic', 100),
                             ('department', 200), ('position', 200), ('comment', 1000)]:
            value = values.get(field)
            if value is not None:
                if not isinstance(value, str):
                    raise InvalidAction
                value = value.strip()
                if len(value) > limit or any(ord(char) < 32 for char in value):
                    raise InvalidAction
                value = value or None
            if field in {'first_name', 'last_name'} and value is None:
                raise InvalidAction
            values[field] = value
        day, month, year = (values.get(key) for key in ('birth_day', 'birth_month', 'birth_year'))
        if type(day) is not int or type(month) is not int or (year is not None and type(year) is not int):
            raise InvalidAction
        try:
            date(year if year is not None else 2000, month, day)
        except (ValueError, OverflowError):
            raise InvalidAction from None
        hired_on = values.get('hired_on')
        if hired_on is not None and type(hired_on) is not date:
            raise InvalidAction
        return values

    async def _link(self, actor, employee, telegram_id):
        if actor.role != Role.ADMIN:
            raise AccessDenied
        current = await self.access_repo.employee_user(employee.id)
        if telegram_id is None:
            if current is not None:
                await self._protect_admin(current)
                current.access_epoch += 1
                current.employee_id, current.is_active = None, False
                from app.repositories.notifications import NotificationRepository
                await self.session.flush()
                await NotificationRepository(self.session).suppress_forbidden()
            return
        if type(telegram_id) is not int or not 0 < telegram_id <= 2**63 - 1:
            raise InvalidAction
        target = await self.access_repo.user(telegram_id)
        # Linking is not registration: new users must first redeem an invitation.
        if target is None or (target.employee_id is not None and target.employee_id != employee.id):
            raise InvalidAction
        if current is not None and current.id != target.id:
            raise InvalidAction
        if not employee.is_active:
            await self._protect_admin(target)
        target.access_epoch += 1
        target.employee_id = employee.id
        from app.services.collection_privacy import bind_beneficiary_identity
        await bind_beneficiary_identity(self.session, employee.id, target.id)

    async def _protect_admin(self, user):
        if user and user.is_active and user.role == Role.ADMIN:
            employee = await self.repo.get(user.employee_id) if user.employee_id is not None else None
            if (employee is None or employee.is_active) and await self.access_repo.active_admin_count() <= 1:
                raise InvalidAction

    async def create(self, actor_id, data, *, private):
        actor = await self._authorize(actor_id, private, write=True)
        values = self._validate(data)
        if 'telegram_id' in data and actor.role != Role.ADMIN:
            raise AccessDenied
        employee = await self.repo.add(Employee(**values))
        if 'telegram_id' in data:
            await self._link(actor, employee, data['telegram_id'])
        audit(self.session, actor.id, 'employee', employee.id, 'created', {'fields': sorted(data)})
        await self.session.flush()
        return employee

    async def update(self, actor_id, employee_id, data, *, private):
        actor = await self._authorize(actor_id, private, write=True)
        employee = await self._get(employee_id)
        before = snapshot(employee)
        if 'telegram_id' in data:
            linked=await self.access_repo.employee_user(employee.id)
            before['linked_user_id']=linked.id if linked else None
        values = self._validate(data, employee)
        if 'telegram_id' in data:
            await self._link(actor, employee, data['telegram_id'])
        for key, value in values.items():
            setattr(employee, key, value)
        employee.version += 1
        after=snapshot(employee)
        if 'telegram_id' in data:
            linked=await self.access_repo.employee_user(employee.id)
            after['linked_user_id']=linked.id if linked else None
        audit(self.session, actor.id, 'employee', employee.id, 'updated', {'fields': sorted(data)},before=before,after=after)
        await self.session.flush()
        return employee

    async def get(self, actor_id, employee_id, *, private):
        await self._authorize(actor_id, private)
        return await self._get(employee_id)

    async def telegram_id(self, actor_id, employee_id, *, private):
        await self._authorize(actor_id, private)
        await self._get(employee_id)
        user = await self.access_repo.employee_user(employee_id)
        return user.telegram_id if user else None

    async def departments(self, actor_id, *, private):
        await self._authorize(actor_id, private)
        return await self.repo.departments()

    async def search(self, actor_id, *, private, query='', status='active', page=0, exclude_id=None,
                     department=None, sort='name', duplicates=False):
        await self._authorize(actor_id, private)
        if (not isinstance(query, str) or len(query) > 100 or status not in {'active', 'archived', 'all'}
                or type(page) is not int or not 0 <= page <= 10000):
            raise InvalidAction
        if (sort not in {'name', 'name_desc', 'department', 'hired'} or type(duplicates) is not bool
                or (department is not None and (not isinstance(department, str) or not 1 <= len(department) <= 200))):
            raise InvalidAction
        if exclude_id is not None and (type(exclude_id) is not int or not 0 < exclude_id < 2**31):
            raise InvalidAction
        return await self.repo.search(query.strip(), status, page, PAGE_SIZE, exclude_id,
                                      department=department, sort=sort, duplicates=duplicates)

    async def set_active(self, actor_id, employee_id, active, *, private):
        actor = await self._authorize(actor_id, private, write=True)
        if type(active) is not bool:
            raise InvalidAction
        employee = await self._get(employee_id)
        user = await self.access_repo.employee_user(employee_id)
        before=snapshot(employee)
        if employee.is_active != active and user and user.role == Role.ADMIN and actor.role != Role.ADMIN:
            raise AccessDenied
        if employee.is_active and not active:
            await self._protect_admin(user)
        if employee.is_active != active:
            if user is not None:
                user.access_epoch += 1
            employee.is_active = active
            employee.version += 1
            audit(self.session, actor.id, 'employee', employee.id, 'restored' if active else 'archived',before=before)
        await self.session.flush()
        from app.repositories.notifications import NotificationRepository
        await NotificationRepository(self.session).suppress_forbidden()
        return employee

    async def request_delete(self, actor_id, employee_id, *, private):
        actor = await self._authorize(actor_id, private, write=True, admin=True)
        employee = await self._get(employee_id)
        await self._deletable(employee_id)
        await self._protect_admin(await self.access_repo.employee_user(employee_id))
        await self.repo.clear_deletions(employee_id, actor.id)
        token = secrets.token_urlsafe(18)
        self.session.add(EmployeeDeletion(
            token_digest=hashlib.sha256(token.encode()).hexdigest(), actor_id=actor.id,
            employee_id=employee_id, employee_version=employee.version,
            expires_at=await self.access_repo.now() + timedelta(minutes=10),
        ))
        await self.session.flush()
        return employee, token

    async def _deletable(self, employee_id):
        beneficiary = await self.session.scalar(select(Collection.id).where(Collection.beneficiary_id == employee_id).limit(1))
        participant = await self.session.scalar(select(CollectionParticipant.id).where(
            CollectionParticipant.employee_id == employee_id).limit(1))
        if beneficiary is not None or participant is not None:
            raise InvalidAction

    async def confirm_delete(self, actor_id, token, *, private, cancel=False):
        actor = await self._authorize(actor_id, private, write=True, admin=True)
        if not isinstance(token, str) or not re.fullmatch(r'[A-Za-z0-9_-]{24}', token):
            raise InvalidAction
        request = await self.repo.deletion(hashlib.sha256(token.encode()).hexdigest())
        if (request is None or request.actor_id != actor.id
                or request.expires_at <= await self.access_repo.now()):
            raise InvalidAction
        employee = await self._get(request.employee_id)
        if cancel:
            await self.session.delete(request)
            await self.session.flush()
            return
        if employee.version != request.employee_version:
            raise InvalidAction
        await self._deletable(employee.id)
        await self._protect_admin(await self.access_repo.employee_user(employee.id))
        before=snapshot(employee)
        await self.repo.delete(employee, await self.access_repo.now())
        audit(self.session, actor.id, 'employee', employee.id, 'deleted',before=before)
        from app.repositories.notifications import NotificationRepository
        await self.session.flush()
        await NotificationRepository(self.session).suppress_forbidden()
