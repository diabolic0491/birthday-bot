from app.audit import snapshot
from datetime import date
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select

from app.models import NonworkingDay, NotificationLog, RecipientChat, Role
from app.repositories.collections import audit
from app.repositories.access import AccessRepository
from app.repositories.notifications import NotificationRepository
from app.services.access import AccessService, InvalidAction


class ReminderService:
    def __init__(self, session):
        self.session = session
        self.repo = NotificationRepository(session)
        self.access_repo = AccessRepository(session)
        self.access = AccessService(self.access_repo)

    async def authorize(self, actor_id, private, *, admin=False, write=False):
        if write:
            await self.access_repo.lock_changes()
        return await self.access.require(actor_id, private=private, roles={Role.ADMIN} if admin else {Role.ADMIN, Role.MANAGER})

    async def started(self, actor_id, *, private):
        await self.access_repo.lock_changes()
        user = await self.access.require(actor_id, private=private)
        if user.started_at is None:
            user.started_at = await self.access_repo.now()
        recipient = await self.repo.recipient(actor_id)
        if recipient is None and user.is_bootstrap and user.role == Role.ADMIN:
            recipient = RecipientChat(chat_id=actor_id, kind='private', user_id=user.id,
                                      approved_by_id=user.id, authorized=True)
            self.session.add(recipient)
            await self.session.flush()
            audit(self.session, user.id, 'recipient', recipient.id, 'started')
        await self.session.flush()
        await self.repo.suppress_forbidden()
        return recipient

    def validate_preferences(self, enabled, days, extra):
        if (type(enabled) is not bool or type(extra) is not bool or not isinstance(days, list)
                or any(type(day) is not int or day not in {0, 1, 3, 7} for day in days)):
            raise InvalidAction

    async def personal(self, actor_id, *, private, enabled=None, days=None, extra=True):
        user = await self.authorize(actor_id, private, write=enabled is not None)
        recipient = await self.repo.recipient(actor_id)
        if (user.started_at is None or recipient is None or not recipient.authorized
                or await self.session.scalar(self.repo.eligible_ids(enabled=False).where(RecipientChat.id == recipient.id)) is None):
            raise InvalidAction
        if enabled is not None:
            before=snapshot(recipient)
            days = recipient.days if days is None else days
            self.validate_preferences(enabled, days, extra)
            recipient.enabled, recipient.days, recipient.extra_workday = enabled, sorted(set(days), reverse=True), extra
            audit(self.session, user.id, 'recipient', recipient.id, 'preferences_changed',before=before)
            await self.session.flush()
            if enabled:
                await self.repo.resume_future(recipient.id, await self.access_repo.now())
            else:
                await self.repo.suppress_forbidden()
        return recipient

    async def group(self, actor_id, chat_id, enabled, days, extra, *, private):
        from app.services.access import SectionUnavailable
        raise SectionUnavailable

    async def assign(self, actor_id, target_id, enabled, *, private):
        actor = await self.authorize(actor_id, private, admin=True, write=True)
        if type(target_id) is not int or not 0 < target_id < 2**63:
            raise InvalidAction
        target = await self.access.require(target_id, private=True, roles={Role.ADMIN, Role.MANAGER})
        if type(enabled) is not bool or target.started_at is None:
            raise InvalidAction
        recipient = await self.repo.recipient(target_id)
        before=snapshot(recipient)
        if recipient is None:
            recipient = RecipientChat(chat_id=target_id, kind='private', user_id=target.id,
                                      approved_by_id=actor.id)
            self.session.add(recipient)
        recipient.authorized = recipient.enabled = enabled
        recipient.approved_by_id = actor.id
        await self.session.flush()
        audit(self.session, actor.id, 'recipient', recipient.id, 'assigned', {'enabled': enabled},before=before)
        await self.repo.suppress_forbidden()
        if enabled:
            await self.repo.resume_future(recipient.id, await self.access_repo.now())
        return recipient

    async def configure(self, actor_id, *, private, timezone=None, hour=9, minute=0, policy='feb28'):
        actor = await self.authorize(actor_id, private, admin=True, write=timezone is not None)
        settings = await self.repo.settings()
        if timezone is not None:
            before=snapshot(settings)
            try:
                ZoneInfo(timezone)
            except (ZoneInfoNotFoundError, ValueError, TypeError):
                raise InvalidAction from None
            if (len(timezone) > 100 or type(hour) is not int or not 0 <= hour <= 23
                    or type(minute) is not int or not 0 <= minute <= 59 or policy not in {'feb28', 'mar1'}):
                raise InvalidAction
            settings.timezone, settings.send_hour, settings.send_minute, settings.leap_policy = timezone, hour, minute, policy
            audit(self.session, actor.id, 'reminders', 1, 'configured', {'timezone': timezone, 'hour': hour, 'minute': minute, 'policy': policy},before=before)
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
        before=snapshot(row)
        if working is None:
            if row is not None:
                await self.session.delete(row)
        elif row is None:
            self.session.add(NonworkingDay(day=day, is_working=working))
        else:
            row.is_working = working
        audit(self.session, actor.id, 'calendar', day.isoformat(), 'changed', {'working': working},before=before,after=({'day':day.isoformat(),'is_working':working} if working is not None else {}))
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
        await self.authorize(actor_id, private, admin=True)
        if type(page) is not int or not 0 <= page <= 10000:
            raise InvalidAction
        model = RecipientChat if recipients else NotificationLog
        query = select(model)
        if not recipients:
            query = query.where(NotificationLog.collection_id.is_(None),
                                ~NotificationLog.kind.like('collection%'))
        return list(await self.session.scalars(query.order_by(model.id.desc()).offset(page * 10).limit(10)))

    async def eligible(self, recipient):
        if recipient is None:
            return False
        return await self.repo.is_eligible(recipient.id)
