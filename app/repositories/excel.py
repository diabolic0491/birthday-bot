from sqlalchemy import delete, select

from app.models import Employee, EmployeeImport, User


class ExcelRepository:
    def __init__(self, session):
        self.session = session

    async def cleanup(self, now):
        await self.session.execute(delete(EmployeeImport).where(EmployeeImport.expires_at <= now))

    async def request(self, digest):
        return await self.session.scalar(select(EmployeeImport).where(
            EmployeeImport.token_digest == digest).execution_options(populate_existing=True))

    async def employees(self, *, status="all",department="",start=None,end=None,limit=10001):
        query=select(Employee,User.telegram_id).outerjoin(User,User.employee_id==Employee.id)
        if status!='all':query=query.where(Employee.is_active==(status=='active'))
        if department:query=query.where(Employee.department==department)
        if start:query=query.where(Employee.hired_on>=start)
        if end:query=query.where(Employee.hired_on<=end)
        return (await self.session.execute(query.order_by(Employee.id).limit(limit))).all()

    async def identities(self):
        return (await self.session.execute(select(Employee.first_name, Employee.last_name,
                    Employee.birth_day, Employee.birth_month))).all()
