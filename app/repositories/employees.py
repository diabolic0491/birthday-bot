from sqlalchemy import delete, func, or_, select, update

from app.models import Employee, EmployeeDeletion, Invitation, User


class EmployeeRepository:
    def __init__(self, session):
        self.session = session

    async def get(self, employee_id):
        return await self.session.get(Employee, employee_id, populate_existing=True)

    async def search(self, query, status, page, page_size, exclude_id=None):
        filters = []
        if exclude_id is not None:
            filters.append(Employee.id != exclude_id)
        if status != 'all':
            filters.append(Employee.is_active.is_(status == 'active'))
        for term in query.split():
            filters.append(or_(*(
                column.icontains(term, autoescape=True) for column in (
                    Employee.first_name, Employee.last_name, Employee.patronymic,
                    Employee.department, Employee.position,
                )
            )))
        total = await self.session.scalar(select(func.count()).select_from(Employee).where(*filters))
        rows = await self.session.scalars(
            select(Employee).where(*filters)
            .order_by(Employee.last_name, Employee.first_name, Employee.id)
            .offset(page * page_size).limit(page_size)
        )
        return list(rows), total

    async def invitable(self, query, page):
        filters=[Employee.is_active.is_(True), ~select(User.id).where(User.employee_id==Employee.id).exists()]
        for term in query.split():
            filters.append(or_(Employee.first_name.icontains(term,autoescape=True), Employee.last_name.icontains(term,autoescape=True)))
        total=await self.session.scalar(select(func.count()).select_from(Employee).where(*filters))
        rows=list(await self.session.scalars(select(Employee).where(*filters).order_by(Employee.last_name,Employee.first_name,Employee.id).offset(page*8).limit(8)))
        return rows,total

    async def add(self, employee):
        self.session.add(employee)
        await self.session.flush()
        return employee

    async def deletion(self, digest):
        return await self.session.scalar(select(EmployeeDeletion).where(EmployeeDeletion.token_digest == digest))

    async def clear_deletions(self, employee_id, actor_id):
        await self.session.execute(delete(EmployeeDeletion).where(
            EmployeeDeletion.employee_id == employee_id, EmployeeDeletion.actor_id == actor_id,
        ))

    async def delete(self, employee, now):
        # Preserve accounts/history, but never let detaching a card restore access.
        await self.session.execute(update(User).where(User.employee_id == employee.id)
                                   .values(employee_id=None, is_active=False, access_epoch=User.access_epoch + 1))
        await self.session.execute(update(Invitation).where(
            Invitation.employee_id == employee.id, Invitation.used_at.is_(None),
            Invitation.revoked_at.is_(None),
        ).values(revoked_at=now))
        await self.session.execute(update(Invitation).where(Invitation.employee_id == employee.id)
                                   .values(employee_id=None))
        await self.session.delete(employee)
        await self.session.flush()
