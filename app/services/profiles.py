from app.audit import snapshot
"""Own profile access without exposing staff fields or permitting rebinding."""
from app.models import Employee, Role
from app.repositories.access import AccessRepository
from app.repositories.collections import audit
from app.services.access import AccessDenied, AccessService, InvalidAction
from app.services.employees import EmployeeService

OWN_FIELDS = {'first_name', 'last_name', 'birth_day', 'birth_month', 'birth_year'}


def parse_name(text):
    if not isinstance(text, str):
        raise InvalidAction
    # Slash explicitly separates a compound first name from the family name.
    parts = text.split('/') if '/' in text else text.split(maxsplit=1)
    if len(parts) != 2 or not all(part.strip() for part in parts):
        raise InvalidAction
    first, last = (part.strip() for part in parts)
    return {'first_name': first, 'last_name': last}


class ProfileService:
    def __init__(self, session):
        self.session = session
        self.repo = AccessRepository(session)
        self.access = AccessService(self.repo)

    async def get(self, actor_id, *, private):
        actor = await self.access.require(actor_id, private=private)
        if actor.employee_id is None:
            if actor.role != Role.EMPLOYEE:
                raise AccessDenied
            return None
        employee = await self.repo.employee(actor.employee_id)
        return {key: getattr(employee, key) for key in OWN_FIELDS | {'id', 'version'}}

    async def save(self, actor_id, data, *, private, expected_version=None):
        await self.repo.lock_changes()
        actor = await self.access.require(actor_id, private=private)
        if not isinstance(data, dict) or not data or data.keys() - OWN_FIELDS:
            raise InvalidAction
        employee = await self.repo.employee(actor.employee_id) if actor.employee_id else None
        if (employee is None and (actor.role != Role.EMPLOYEE or expected_version is not None)
                or employee is not None and employee.version != expected_version):
            raise InvalidAction
        before=snapshot(employee)
        values = EmployeeService(self.session)._validate(data, employee)
        if employee is None:
            employee = Employee(**values)
            self.session.add(employee)
            await self.session.flush()
            actor.employee_id = employee.id
            # No name matching or caller-supplied link is accepted.
            from app.services.collection_privacy import bind_beneficiary_identity
            await bind_beneficiary_identity(self.session, employee.id, actor.id)
        else:
            for key in OWN_FIELDS:
                setattr(employee, key, values[key])
            employee.version += 1
        audit(self.session, actor.id, 'employee', employee.id, 'own_profile_saved', {'fields': sorted(data)},before=before)
        await self.session.flush()
        from app.services.notifications import NotificationPlanner
        await NotificationPlanner(self.session).plan()
        await self.session.flush()
        return {key: getattr(employee, key) for key in OWN_FIELDS | {'id', 'version'}}
