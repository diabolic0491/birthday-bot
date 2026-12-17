import uuid
from datetime import timedelta

from sqlalchemy import and_, case, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import aliased

from app.models import Employee, NonworkingDay, NotificationLog, RecipientChat, ReminderSettings, Role, User


class NotificationRepository:
    def __init__(self, session):
        self.session = session

    def eligible_ids(self, *, enabled=True):
        owner, grantor = aliased(User), aliased(User)
        owner_employee, grantor_employee = aliased(Employee), aliased(Employee)
        return (select(RecipientChat.id).join(owner, owner.id == RecipientChat.user_id)
                .join(grantor, grantor.id == RecipientChat.approved_by_id)
                .outerjoin(owner_employee, owner_employee.id == owner.employee_id)
                .outerjoin(grantor_employee, grantor_employee.id == grantor.employee_id)
                .where(RecipientChat.kind == 'private', RecipientChat.enabled.is_(True) if enabled else True,
                       RecipientChat.authorized.is_(True), RecipientChat.chat_id == owner.telegram_id,
                       owner.is_active.is_(True), owner.role.in_([Role.ADMIN, Role.MANAGER]),
                       owner.started_at.is_not(None), grantor.is_active.is_(True), grantor.role == Role.ADMIN,
                       or_(owner.employee_id.is_(None), owner_employee.is_active.is_(True)),
                       or_(grantor.employee_id.is_(None), grantor_employee.is_active.is_(True))))

    async def is_eligible(self, recipient_id):
        return (await self.session.scalar(self.eligible_ids().where(RecipientChat.id == recipient_id))) is not None

    async def suppress_forbidden(self):
        # Never erase sent history. A fenced in-flight attempt remains uncertain.
        await self.session.execute(update(NotificationLog).where(
            NotificationLog.status.in_(['pending', 'retry', 'sending']),
            or_(NotificationLog.collection_id.is_not(None), NotificationLog.kind.like('collection%'),
                NotificationLog.recipient_id.not_in(self.eligible_ids())),
        ).values(status='skipped', last_error='ux_v2_policy', claim_token=None, lease_until=None,
                 uncertain=or_(NotificationLog.uncertain, NotificationLog.status == 'sending')))
        await self.session.execute(update(RecipientChat).where(
            RecipientChat.id.not_in(self.eligible_ids(enabled=False)),
        ).values(enabled=False, authorized=False))

    async def resume_future(self, recipient_id, now):
        """Explicit enable only: no sent, attempted, expired or financial jobs."""
        await self.session.execute(update(NotificationLog).where(
            NotificationLog.recipient_id == recipient_id,
            NotificationLog.recipient_id.in_(self.eligible_ids()),
            NotificationLog.status == 'skipped', NotificationLog.last_error == 'ux_v2_policy',
            NotificationLog.attempts == 0, NotificationLog.uncertain.is_(False),
            NotificationLog.due_at >= now, NotificationLog.expires_at > now,
            NotificationLog.collection_id.is_(None),
            NotificationLog.kind.in_(['birthday', 'event', 'monthly_summary']),
        ).values(status='pending', last_error=None, next_attempt_at=NotificationLog.due_at))

    async def settings(self):
        return await self.session.get(ReminderSettings, 1, populate_existing=True)

    async def recipient(self, chat_id):
        return await self.session.scalar(select(RecipientChat).where(RecipientChat.chat_id == chat_id)
                                         .execution_options(populate_existing=True))

    async def calendar(self):
        return dict((await self.session.execute(select(NonworkingDay.day, NonworkingDay.is_working))).all())

    async def save_intent(self, values):
        await self.save_intents([values])

    async def save_intents(self, values):
        if not values:
            return
        # A terminal result is never reset by repeated planning or a restart.
        statement = insert(NotificationLog).values(values)
        await self.session.execute(statement.on_conflict_do_update(
            constraint='notification_event_key',
            set_={**{key: getattr(statement.excluded, key) for key in ('reasons', 'due_at', 'expires_at')},
                  'next_attempt_at': case((NotificationLog.status == 'pending', statement.excluded.due_at),
                                          else_=func.greatest(NotificationLog.next_attempt_at, statement.excluded.due_at))},
            where=NotificationLog.status.in_(['pending', 'retry']),
        ))

    async def claim(self, now):
        await self.suppress_forbidden()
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
