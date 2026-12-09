from datetime import date
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import and_, or_, select

from app.models import Collection, NonworkingDay, NotificationLog, RecipientChat, Role, User
from app.repositories.collections import visible_collection, audit
from app.repositories.access import AccessRepository
from app.repositories.notifications import NotificationRepository
from app.services.access import AccessDenied, AccessService, InvalidAction


class ReminderService:
    def __init__(self, session):
        self.session = session
        self.repo = NotificationRepository(session)
        self.access_repo = AccessRepository(session)
        self.access = AccessService(self.access_repo)

    async def authorize(self, actor_id, private, *, admin=False, write=False):
        if write:
            await self.access_repo.lock_changes()
        return await self.access.require(actor_id, private=private, roles={Role.ADMIN} if admin else None)

    async def started(self, actor_id, *, private):
        user = await self.authorize(actor_id, private, write=True)
        if user.started_at is None:
            user.started_at = await self.access_repo.now()
        recipient = await self.repo.recipient(actor_id)
        if recipient is None:
            recipient = RecipientChat(chat_id=actor_id, kind='private', user_id=user.id, approved_by_id=user.id)
            self.session.add(recipient)
            await self.session.flush()
            audit(self.session, user.id, 'recipient', recipient.id, 'started')
        await self.session.flush()
        return recipient

    def validate_preferences(self, enabled, days, extra):
        if (type(enabled) is not bool or type(extra) is not bool or not isinstance(days, list)
                or any(type(day) is not int or day not in {0, 1, 3, 7} for day in days)):
            raise InvalidAction

    async def personal(self, actor_id, *, private, enabled=None, days=None, extra=True):
        user = await self.authorize(actor_id, private, write=enabled is not None)
        recipient = await self.repo.recipient(actor_id)
        if user.started_at is None or recipient is None:
            raise InvalidAction
        if enabled is not None:
            days = recipient.days if days is None else days
            self.validate_preferences(enabled, days, extra)
            recipient.enabled, recipient.days, recipient.extra_workday = enabled, sorted(set(days), reverse=True), extra
            audit(self.session, user.id, 'recipient', recipient.id, 'preferences_changed')
            await self.session.flush()
        return recipient

    async def group(self, actor_id, chat_id, enabled, days, extra, *, private):
        actor = await self.authorize(actor_id, private, admin=True, write=True)
        if type(chat_id) is not int or not -(2**63) <= chat_id < 0:
            raise InvalidAction
        self.validate_preferences(enabled, days, extra)
        recipient = await self.repo.recipient(chat_id)
        if recipient is None:
            recipient = RecipientChat(chat_id=chat_id, kind='group', approved_by_id=actor.id)
            self.session.add(recipient)
        recipient.enabled, recipient.days, recipient.extra_workday = enabled, sorted(set(days), reverse=True), extra
        recipient.approved_by_id = actor.id
        await self.session.flush()
        audit(self.session, actor.id, 'recipient', recipient.id, 'group_changed')
        return recipient

    async def configure(self, actor_id, *, private, timezone=None, hour=9, minute=0, policy='feb28'):
        actor = await self.authorize(actor_id, private, admin=True, write=timezone is not None)
        settings = await self.repo.settings()
        if timezone is not None:
            try:
                ZoneInfo(timezone)
            except (ZoneInfoNotFoundError, ValueError, TypeError):
                raise InvalidAction from None
            if (len(timezone) > 100 or type(hour) is not int or not 0 <= hour <= 23
                    or type(minute) is not int or not 0 <= minute <= 59 or policy not in {'feb28', 'mar1'}):
                raise InvalidAction
            settings.timezone, settings.send_hour, settings.send_minute, settings.leap_policy = timezone, hour, minute, policy
            audit(self.session, actor.id, 'reminders', 1, 'configured', {'timezone': timezone, 'hour': hour, 'minute': minute, 'policy': policy})
            await self.session.flush()
        return settings

    async def calendar_config(self, actor_id, *, private):
        await self.authorize(actor_id, private)
        return await self.repo.settings()

    async def workday(self, actor_id, day, working, *, private):
        actor = await self.authorize(actor_id, private, admin=True, write=True)
        if type(day) is not date or (working is not None and type(working) is not bool):
            raise InvalidAction
        row = await self.session.get(NonworkingDay, day)
        if working is None:
            if row is not None:
                await self.session.delete(row)
        elif row is None:
            self.session.add(NonworkingDay(day=day, is_working=working))
        else:
            row.is_working = working
        audit(self.session, actor.id, 'calendar', day.isoformat(), 'changed', {'working': working})
        await self.session.flush()

    async def workdays(self, actor_id, year, *, private, page=0):
        await self.authorize(actor_id, private, admin=True)
        if (type(year) is not int or not 1970 <= year <= 9998
                or type(page) is not int or not 0 <= page <= 10000):
            raise InvalidAction
        return list(await self.session.scalars(select(NonworkingDay).where(
            NonworkingDay.day >= date(year, 1, 1), NonworkingDay.day < date(year + 1, 1, 1),
        ).order_by(NonworkingDay.day).offset(page * 20).limit(20)))

    async def journal(self, actor_id, *, private, page=0, recipients=False):
        actor = await self.authorize(actor_id, private, admin=True)
        if type(page) is not int or not 0 <= page <= 10000:
            raise InvalidAction
        model = RecipientChat if recipients else NotificationLog
        query = select(model)
        if not recipients:
            visible = select(Collection.id).where(visible_collection(actor))
            own_recipient = select(RecipientChat.id).where(RecipientChat.user_id == actor.id)
            responsible = select(Collection.id).where(Collection.responsible_id == actor.id)
            query = query.where(or_(NotificationLog.collection_id.is_(None), and_(
                NotificationLog.collection_id.in_(visible), or_(NotificationLog.collection_id.in_(responsible),
                                                                NotificationLog.recipient_id.in_(own_recipient)),
            )))
        return list(await self.session.scalars(query.order_by(model.id.desc()).offset(page * 10).limit(10)))

    async def eligible(self, recipient):
        if recipient is None or not recipient.enabled:
            return False
        user_id = recipient.user_id if recipient.kind == 'private' else recipient.approved_by_id
        user = await self.session.get(User, user_id, populate_existing=True)
        if user is None:
            return False
        try:
            await self.access.require(user.telegram_id, private=True,
                                      roles={Role.ADMIN} if recipient.kind == 'group' else None)
        except AccessDenied:
            return False
        return recipient.kind == 'group' or (user.started_at is not None and recipient.chat_id == user.telegram_id)
