import uuid
from datetime import timedelta

from sqlalchemy import and_, case, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert

from app.models import NonworkingDay, NotificationLog, RecipientChat, ReminderSettings


class NotificationRepository:
    def __init__(self, session):
        self.session = session

    async def settings(self):
        return await self.session.get(ReminderSettings, 1, populate_existing=True)

    async def recipient(self, chat_id):
        return await self.session.scalar(select(RecipientChat).where(RecipientChat.chat_id == chat_id)
                                         .execution_options(populate_existing=True))

    async def calendar(self):
        return dict((await self.session.execute(select(NonworkingDay.day, NonworkingDay.is_working))).all())

    async def save_intent(self, values):
        # A terminal result is never reset by repeated planning or a restart.
        statement = insert(NotificationLog).values(**values)
        await self.session.execute(statement.on_conflict_do_update(
            constraint='notification_event_key',
            set_={**{key: getattr(statement.excluded, key) for key in ('reasons', 'due_at', 'expires_at')},
                  'next_attempt_at': case((NotificationLog.status == 'pending', statement.excluded.due_at),
                                          else_=func.greatest(NotificationLog.next_attempt_at, statement.excluded.due_at))},
            where=NotificationLog.status.in_(['pending', 'retry']),
        ))

    async def claim(self, now):
        row = await self.session.scalar(select(NotificationLog).where(or_(
            and_(NotificationLog.status.in_(['pending', 'retry']), NotificationLog.next_attempt_at <= now,
                 NotificationLog.due_at <= now),
            and_(NotificationLog.status == 'sending', NotificationLog.lease_until <= now),
        )).order_by(NotificationLog.next_attempt_at, NotificationLog.id).with_for_update(skip_locked=True).limit(1))
        if row is None:
            return None
        if row.status == 'sending':
            row.uncertain = True
        row.status = 'sending'
        row.claim_token = uuid.uuid4().hex
        row.lease_until = now + timedelta(seconds=120)
        row.attempts += 1
        await self.session.flush()
        return row.id, row.claim_token

    async def finish(self, row_id, token, **values):
        result = await self.session.execute(update(NotificationLog).where(
            NotificationLog.id == row_id, NotificationLog.claim_token == token,
            NotificationLog.status == 'sending',
        ).values(**values, claim_token=None, lease_until=None))
        return result.rowcount == 1
