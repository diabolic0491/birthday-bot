"""Explicit admin-only private announcements, independent of automatic notification policy."""
import asyncio
from collections import Counter
from datetime import timedelta

from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter
from sqlalchemy import select, update, func, or_, and_
from app.models import Employee, User, Role, ManualBroadcast as Broadcast, ManualBroadcastRecipient as Recipient
from app.repositories.access import AccessRepository
from app.services.access import AccessService, AccessDenied, InvalidAction
from app.repositories.collections import audit

MAX_RECIPIENTS = 500
MAX_TEXT = 1000
DRAFT_TTL = timedelta(minutes=10)
DELIVERY_TTL = timedelta(minutes=15)
COOLDOWN = timedelta(minutes=5)
ATTEMPT_TIMEOUT = 10
STATES = ('pending', 'attempting', 'sent', 'error', 'uncertain', 'skipped')


class BroadcastChanged(InvalidAction):
    pass


class BroadcastBusy(InvalidAction):
    pass


def eligibility():
    # An employee must be onboarded; a staff account without a card is valid.
    # User.started_at is set only by private /start and no group is a User.
    return (User.is_active.is_(True), User.started_at.is_not(None), User.telegram_id > 0,
            or_(Employee.is_active.is_(True),
                and_(User.employee_id.is_(None), User.role.in_([Role.ADMIN, Role.MANAGER]))))


def clean_body(value):
    if not isinstance(value, str):
        raise InvalidAction
    value = value.strip()
    if not 1 <= len(value) <= MAX_TEXT or any(not c.isprintable() and c not in '\n\t' for c in value):
        raise InvalidAction
    return value


async def counts(session, job):
    rows = (await session.execute(select(Recipient.status, func.count()).where(Recipient.broadcast_id == job.id)
                                  .group_by(Recipient.status))).all()
    result = {state: 0 for state in STATES}
    result.update(dict(rows))
    return dict(id=job.id, status=job.status, count=sum(result.values()), expires_at=job.expires_at.isoformat(),
                **result)


async def finish(session, job, now):
    result = await counts(session, job)
    if result['pending'] or result['attempting']:
        return
    job.status, job.body, job.finished_at = 'finished', None, now
    audit(session, job.actor_id, 'manual_broadcast', job.id, 'finished', {'count': result['count']},
          result='success' if result['sent'] == result['count'] else 'unknown')


async def abandon(session, job, now, status='cancelled'):
    await session.execute(update(Recipient).where(Recipient.broadcast_id == job.id, Recipient.status == 'pending')
                          .values(status='skipped', finished_at=now))
    # No attempts exist for a draft. Queued work is finalized separately.
    job.status, job.body, job.finished_at = status, None, now
    result = await counts(session, job)
    audit(session, job.actor_id, 'manual_broadcast', job.id, status, {'count': result['count']})


class BroadcastService:
    def __init__(self, session):
        self.session = session
        self.repo = AccessRepository(session)
        self.access = AccessService(self.repo)

    async def require(self, telegram_id, *, private):
        await self.repo.lock_changes()
        return await self.access.require(telegram_id, private=private, roles={Role.ADMIN})

    async def eligible(self, ids=None):
        statement = (select(User.id, User.access_epoch, User.role, Employee.first_name, Employee.last_name)
            .outerjoin(Employee, Employee.id == User.employee_id).where(*eligibility())
            .order_by(Employee.last_name.nulls_last(), Employee.first_name.nulls_last(), User.id))
        if ids is not None:
            statement = statement.where(User.id.in_(ids))
        rows = (await self.session.execute(statement.limit(MAX_RECIPIENTS + 1))).all()
        if len(rows) > MAX_RECIPIENTS:
            raise BroadcastBusy
        return rows

    @staticmethod
    def label(row):
        return dict(id=row.id, name=f'{row.first_name} {row.last_name}' if row.first_name else
                    ('Администратор без карточки' if row.role == Role.ADMIN else 'Менеджер без карточки'))

    @classmethod
    def labels(cls, rows):
        labels = [cls.label(row) for row in rows]
        duplicates = Counter(label['name'] for label in labels)
        for label in labels:
            if duplicates[label['name']] > 1:
                # Internal account number disambiguates names, never Telegram IDs.
                label['name'] += f' · №{label["id"]}'
        return labels

    async def recipients(self, telegram_id, *, private):
        await self.require(telegram_id, private=private)
        return self.labels(await self.eligible())

    async def owned(self, actor, identifier):
        if type(identifier) is not int or not 1 <= identifier < 2**31:
            raise InvalidAction
        job = await self.session.get(Broadcast, identifier, with_for_update=True, populate_existing=True)
        if job is None or job.actor_id != actor.id:
            raise AccessDenied
        return job

    async def preview(self, telegram_id, body, selected, *, private):
        actor = await self.require(telegram_id, private=private)
        body = clean_body(body)
        if (type(selected) is not list or not 1 <= len(selected) <= MAX_RECIPIENTS
                or any(type(i) is not int or not 0 < i < 2**31 for i in selected)
                or len(set(selected)) != len(selected)):
            raise InvalidAction
        roster = await self.eligible()
        rows = [r for r in roster if r.id in selected]
        if {r.id for r in rows} != set(selected):
            raise BroadcastChanged
        now = await self.repo.now()
        old = (await self.session.scalars(select(Broadcast).where(Broadcast.actor_id == actor.id,
                                                Broadcast.status == 'draft').with_for_update())).all()
        for job in old:
            await abandon(self.session, job, now)
        job = Broadcast(actor_id=actor.id, actor_epoch=actor.access_epoch, body=body, expires_at=now + DRAFT_TTL)
        self.session.add(job)
        await self.session.flush()
        self.session.add_all(Recipient(broadcast_id=job.id, user_id=r.id, access_epoch=r.access_epoch) for r in rows)
        await self.session.flush()
        audit(self.session, actor.id, 'manual_broadcast', job.id, 'previewed', {'count': len(rows)})
        return (await counts(self.session, job)) | dict(text=body, recipients=[label for label in self.labels(roster) if label['id'] in selected])

    async def confirm(self, telegram_id, identifier, *, private):
        actor = await self.require(telegram_id, private=private)
        job = await self.owned(actor, identifier)
        if job.confirmed_at is not None:
            return await counts(self.session, job)  # double click/replay cannot queue again
        now = await self.repo.now()
        if job.status != 'draft' or job.expires_at <= now or job.actor_epoch != actor.access_epoch or not job.body:
            raise BroadcastChanged
        recent = await self.session.scalar(select(Broadcast.id).where(or_(Broadcast.status == 'queued',
            Broadcast.confirmed_at > now - COOLDOWN)).limit(1))
        if recent:
            raise BroadcastBusy
        selected = dict((await self.session.execute(select(Recipient.user_id, Recipient.access_epoch)
                            .where(Recipient.broadcast_id == job.id))).all())
        if not selected or {r.id: r.access_epoch for r in await self.eligible(list(selected))} != selected:
            raise BroadcastChanged
        job.status, job.confirmed_at, job.expires_at = 'queued', now, now + DELIVERY_TTL
        audit(self.session, actor.id, 'manual_broadcast', job.id, 'queued', {'count': len(selected)})
        return await counts(self.session, job)

    async def cancel(self, telegram_id, identifier, *, private):
        actor = await self.require(telegram_id, private=private)
        job = await self.owned(actor, identifier)
        if job.status == 'draft':
            await abandon(self.session, job, await self.repo.now())
        elif job.status not in ('cancelled', 'expired'):
            raise BroadcastChanged
        return await counts(self.session, job)

    async def status(self, telegram_id, identifier, *, private):
        actor = await self.require(telegram_id, private=private)
        return await counts(self.session, await self.owned(actor, identifier))

    async def latest(self, telegram_id, *, private):
        actor = await self.require(telegram_id, private=private)
        job = await self.session.scalar(select(Broadcast).where(Broadcast.actor_id == actor.id,
            Broadcast.confirmed_at.is_not(None)).order_by(Broadcast.id.desc()).limit(1))
        return await counts(self.session, job) if job else None


class BroadcastWorker:
    """One bounded attempt per recipient, consumed only by the polling bot."""
    def __init__(self, sessions, sender):
        self.sessions, self.sender = sessions, sender

    async def run_one(self):
        async with self.sessions.begin() as s:
            s.info['audit_source'] = 'system'
            service = BroadcastService(s)
            await service.repo.lock_changes()
            now = await service.repo.now()
            # A crash/timeout can leave an attempt uncertain; never requeue.
            await s.execute(update(Recipient).where(Recipient.status == 'attempting',
                Recipient.attempted_at <= now - timedelta(seconds=30)).values(status='uncertain', finished_at=now))
            expired = (await s.scalars(select(Broadcast).where(Broadcast.status.in_(['draft','queued']),
                Broadcast.expires_at <= now).with_for_update())).all()
            for job in expired:
                if job.status == 'draft':
                    await abandon(s, job, now, 'expired')
                else:
                    await s.execute(update(Recipient).where(Recipient.broadcast_id == job.id, Recipient.status == 'pending')
                                    .values(status='skipped', finished_at=now))
                    await finish(s, job, now)
            job = await s.scalar(select(Broadcast).where(Broadcast.status == 'queued',
                Broadcast.expires_at > now).order_by(Broadcast.id).with_for_update().limit(1))
            if job is None:
                return False
            row = await s.scalar(select(Recipient).where(Recipient.broadcast_id == job.id,
                Recipient.status == 'pending').order_by(Recipient.user_id).with_for_update().limit(1))
            if row is None:
                await finish(s, job, now)
                return False
            actor = await s.get(User, job.actor_id, populate_existing=True)
            try:
                if actor is None or actor.access_epoch != job.actor_epoch or not job.body:
                    raise AccessDenied
                await service.require(actor.telegram_id, private=True)
            except AccessDenied:
                await s.execute(update(Recipient).where(Recipient.broadcast_id == job.id, Recipient.status == 'pending')
                                .values(status='skipped', finished_at=now))
                await finish(s, job, now)
                return True
            eligible = await service.eligible([row.user_id])
            if not eligible or eligible[0].access_epoch != row.access_epoch:
                row.status, row.finished_at = 'skipped', now
                await s.flush()
                await finish(s, job, now)
                return True
            target = await s.get(User, row.user_id, populate_existing=True)
            if target is None:
                row.status, row.finished_at = 'skipped', now
                await s.flush()
                await finish(s, job, now)
                return True
            # This transaction rechecks access immediately before committing an irreversible attempt.
            # A concurrent revocation after commit cannot recall an in-flight Telegram request.
            identifier, user_id, chat_id, body = job.id, row.user_id, target.telegram_id, job.body
            row.status, row.attempted_at = 'attempting', now
        try:
            await asyncio.wait_for(self.sender(chat_id, body), timeout=ATTEMPT_TIMEOUT)
            outcome = 'sent'
        except (TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter):
            outcome = 'error'
        except Exception:
            outcome = 'uncertain'
        async with self.sessions.begin() as s:
            s.info['audit_source'] = 'system'
            repo = AccessRepository(s)
            await repo.lock_changes()
            job = await s.get(Broadcast, identifier, with_for_update=True)
            row = await s.get(Recipient, (identifier, user_id), with_for_update=True)
            if row and row.status == 'attempting':
                now = await repo.now()
                row.status, row.finished_at = outcome, now
                await s.flush()
                await finish(s, job, now)
        return True
