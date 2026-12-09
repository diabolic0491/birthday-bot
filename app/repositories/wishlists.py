from sqlalchemy import or_, select

from app.models import Employee, WishlistItem


class WishlistRepository:
    def __init__(self, session):
        self.session = session

    async def get(self, item_id):
        return await self.session.get(WishlistItem, item_id, populate_existing=True)

    async def items(self, employee_id, page):
        return list(await self.session.scalars(select(WishlistItem).where(WishlistItem.employee_id == employee_id)
                                               .order_by(WishlistItem.id).offset(page * 8).limit(8)))

    async def directory(self, query, page):
        statement = select(Employee.id, Employee.first_name, Employee.last_name).where(Employee.is_active.is_(True))
        for term in query.split():
            statement = statement.where(or_(Employee.first_name.icontains(term, autoescape=True),
                                             Employee.last_name.icontains(term, autoescape=True)))
        return (await self.session.execute(statement.order_by(Employee.last_name, Employee.first_name, Employee.id)
                                           .offset(page * 8).limit(8))).all()
