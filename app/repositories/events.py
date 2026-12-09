from sqlalchemy import delete, or_, select

from app.models import CorporateEvent, Employee, EventRecipient, RecipientChat


class EventRepository:
    def __init__(self, session):
        self.session = session

    async def get(self, identifier):
        return await self.session.get(CorporateEvent, identifier, populate_existing=True)

    async def scheduled(self, start, end, *, recipient_id=None, staff=False, private=True):
        query = select(CorporateEvent).where(
            CorporateEvent.cancelled.is_(False), CorporateEvent.starts_on <= end,
            or_(CorporateEvent.annual, CorporateEvent.starts_on >= start),
        )
        if not staff:
            assigned = select(EventRecipient.event_id).where(EventRecipient.recipient_id == recipient_id)
            visible = CorporateEvent.id.in_(assigned)
            if private:
                visible = or_(CorporateEvent.all_private, visible)
            query = query.where(visible)
        return list(await self.session.scalars(query.execution_options(populate_existing=True)))

    async def birthdays(self):
        return (await self.session.execute(select(
            Employee.id, Employee.first_name, Employee.last_name, Employee.birth_day, Employee.birth_month,
        ).where(Employee.is_active.is_(True)))).all()

    async def audience(self, event_id):
        return list(await self.session.scalars(select(EventRecipient.recipient_id)
                    .where(EventRecipient.event_id == event_id).order_by(EventRecipient.recipient_id)))

    async def replace_audience(self, event_id, ids):
        await self.session.execute(delete(EventRecipient).where(EventRecipient.event_id == event_id))
        self.session.add_all(EventRecipient(event_id=event_id, recipient_id=i) for i in ids)

    async def recipient(self, recipient_id):
        return await self.session.get(RecipientChat, recipient_id, populate_existing=True)
