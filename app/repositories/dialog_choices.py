from sqlalchemy import or_, select

from app.models import CorporateEvent, Employee, Invitation, RecipientChat, Role, User


class DialogChoiceRepository:
    def __init__(self, session):
        self.session = session

    async def users(self, query, page, *, staff=False, unlinked=False):
        statement = select(User, Employee).outerjoin(Employee, Employee.id == User.employee_id)
        if staff:
            statement = statement.where(User.role.in_({Role.ADMIN, Role.MANAGER}), User.is_active.is_(True),
                                        or_(User.employee_id.is_(None), Employee.is_active.is_(True)))
        if unlinked:
            statement = statement.where(User.employee_id.is_(None))
        if query:
            statement = statement.where(or_(Employee.first_name.icontains(query, autoescape=True),
                                            Employee.last_name.icontains(query, autoescape=True)))
        return (await self.session.execute(statement.order_by(User.id).offset(page * 8).limit(8))).all()

    async def events(self, query, page):
        statement = select(CorporateEvent).where(CorporateEvent.cancelled.is_(False))
        if query:
            statement = statement.where(CorporateEvent.title.icontains(query, autoescape=True))
        return list(await self.session.scalars(statement.order_by(CorporateEvent.id).offset(page * 8).limit(8)))

    async def recipients(self):
        return list(await self.session.scalars(select(RecipientChat).where(
            RecipientChat.enabled.is_(True)).order_by(RecipientChat.id)))

    async def invitations(self, page):
        return list(await self.session.scalars(select(Invitation).order_by(Invitation.id.desc()).offset(page * 8).limit(8)))
