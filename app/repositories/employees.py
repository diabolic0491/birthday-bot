from sqlalchemy import delete, func, or_, select, update

from app.models import Employee, EmployeeDeletion, Invitation, User


class EmployeeRepository:
    def __init__(self, session):
        self.session = session

    async def get(self, employee_id):
        return await self.session.get(Employee, employee_id, populate_existing=True)

    @staticmethod
    def duplicate_ids():
        # Candidates only: same normalized name and birthday, never automatic merge.
        ranked = select(Employee.id, func.count().over(partition_by=(
            func.lower(func.btrim(Employee.first_name)), func.lower(func.btrim(Employee.last_name)),
            Employee.birth_day, Employee.birth_month,
        )).label('matches')).subquery()
        return select(ranked.c.id).where(ranked.c.matches > 1)

    async def departments(self):
        return list(await self.session.scalars(select(Employee.department).where(
            Employee.department.is_not(None)).distinct().order_by(Employee.department)))

    async def search(self, query, status, page, page_size, exclude_id=None, *,
                     department=None, sort='name', duplicates=False):
        filters = []
        if exclude_id is not None:
            filters.append(Employee.id != exclude_id)
        if status != 'all':
            filters.append(Employee.is_active.is_(status == 'active'))
        if department is not None:
            filters.append(Employee.department == department)
        if duplicates:
            filters.append(Employee.id.in_(self.duplicate_ids()))
        for term in query.split():
            filters.append(or_(*(
                column.icontains(term, autoescape=True) for column in (
                    Employee.first_name, Employee.last_name, Employee.patronymic,
                    Employee.department, Employee.position,
                )
            )))
        total = await self.session.scalar(select(func.count()).select_from(Employee).where(*filters))
        orders = {
            'name': (Employee.last_name, Employee.first_name, Employee.id),
            'name_desc': (Employee.last_name.desc(), Employee.first_name.desc(), Employee.id.desc()),
            'department': (Employee.department.asc().nulls_last(), Employee.last_name, Employee.first_name, Employee.id),
            'hired': (Employee.hired_on.desc().nulls_last(), Employee.last_name, Employee.first_name, Employee.id),
        }
        rows = await self.session.scalars(
            select(Employee).where(*filters)
            .order_by(*orders[sort])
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
