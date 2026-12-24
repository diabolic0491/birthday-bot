"""Bounded aggregate queries, without account identifiers or financial joins."""
from datetime import timedelta
from sqlalchemy import func, select
from app.models import Employee, NotificationLog, RecipientChat, User, WishlistItem


class DashboardRepository:
    def __init__(self, session):
        self.session = session

    async def counts(self, *, admin):
        wished = select(WishlistItem.id).where(WishlistItem.employee_id == Employee.id).exists()
        columns = [func.count().filter(Employee.is_active).label('active'),
                   func.count().filter(~Employee.is_active).label('archived'),
                   func.count().filter(Employee.is_active, ~wished).label('empty_wishes')]
        if admin:
            connected = select(User.id).where(User.employee_id == Employee.id,
                User.is_active.is_(True), User.started_at.is_not(None)).exists()
            columns.append(func.count().filter(Employee.is_active, ~connected).label('unconnected'))
        return dict((await self.session.execute(select(*columns).select_from(Employee))).one()._mapping)

    async def failures(self, now):
        return await self.session.scalar(select(func.count()).select_from(NotificationLog)
            .join(RecipientChat, RecipientChat.id == NotificationLog.recipient_id)
            .where(NotificationLog.collection_id.is_(None),
                NotificationLog.kind.in_(['birthday', 'event', 'monthly_summary']),
                RecipientChat.kind == 'private', NotificationLog.due_at >= now - timedelta(days=30),
                NotificationLog.due_at <= now,
                (NotificationLog.status.in_(['failed', 'retry']) | NotificationLog.uncertain)))
