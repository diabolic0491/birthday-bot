"""Short-lived private document intents, consumed by the existing bot scheduler."""
import asyncio
from datetime import timedelta,date
from zoneinfo import ZoneInfo
from sqlalchemy import select,delete,or_,and_
from app.models import FileDelivery,ApiSession,User,Role,AuditLog
from app.repositories.access import AccessRepository
from app.services.access import AccessService,AccessDenied,InvalidAction
from app.services.excel import ExcelService
from app.services.reminders import ReminderService
from app.repositories.collections import audit

KINDS={'template','employees','events','calendar','wishes','audit'}
async def artifact(session,actor_id,parameters):
    p=dict(parameters);kind=p.pop('kind')
    if kind not in KINDS:raise InvalidAction
    service=ExcelService(session)
    if kind=='template':data=await service.template(actor_id,private=True,mode=p.get('mode','create'))
    else:
        for field in ('start','end','month'):
            if p.get(field):p[field]=date.fromisoformat(p[field])
        data=await service.export(actor_id,kind,private=True,**p)
    settings=await service.employees.access_repo.now()
    zone=ZoneInfo((await ReminderService(session).repo.settings()).timezone)
    return data,f'birthdai-{kind}-{settings.astimezone(zone).date().isoformat()}.xlsx'

class FileDeliveryService:
    def __init__(self,session):self.session=session;self.repo=AccessRepository(session)
    async def require(self,telegram_id,parameters):
        kind=parameters.get('kind')
        if kind not in KINDS:raise InvalidAction
        actor=await AccessService(self.repo).require(telegram_id,private=True,roles={Role.ADMIN,Role.MANAGER} if kind=='template' else {Role.ADMIN})
        if actor.started_at is None or actor.telegram_id<=0:raise InvalidAction
        return actor
    async def queue(self,telegram_id,login,parameters):
        actor=await self.require(telegram_id,parameters)
        now=await self.repo.now()
        if login.user_id!=actor.id or login.revoked_at or login.expires_at<=now or login.access_epoch!=actor.access_epoch:raise AccessDenied
        recent=await self.session.scalar(select(FileDelivery.id).where(FileDelivery.actor_id==actor.id,or_(FileDelivery.created_at>now-timedelta(seconds=30),and_(FileDelivery.status.in_(['pending','sending']),FileDelivery.expires_at>now))).limit(1))
        if recent:raise InvalidAction
        # Validate the request shape here; build the artifact once in the worker.
        job=FileDelivery(actor_id=actor.id,session_digest=login.digest,parameters=parameters,expires_at=min(login.expires_at,now+timedelta(minutes=5)))
        self.session.add(job);await self.session.flush()
        audit(self.session,actor.id,'file_delivery',job.id,'queued')
        return job.id
    async def get(self,telegram_id,identifier):
        actor=await AccessService(self.repo).require(telegram_id,private=True,roles={Role.ADMIN,Role.MANAGER})
        if type(identifier) is not int or not 0<identifier<2**31:raise InvalidAction
        job=await self.session.get(FileDelivery,identifier,populate_existing=True)
        if job is None or job.actor_id!=actor.id:raise AccessDenied
        await self.require(telegram_id,job.parameters)
        return job

TERMINAL = {'sent', 'expired', 'uncertain', 'failed'}


async def finish(session, job, status, reason=None):
    if job.status in TERMINAL:
        return
    queued = await session.scalar(select(AuditLog).where(
        AuditLog.entity == 'file_delivery', AuditLog.entity_id == str(job.id),
        AuditLog.action == 'queued').order_by(AuditLog.id.desc()).limit(1))
    session.info['audit_source'] = 'system'
    if queued:
        session.info.setdefault('audit_actors', {}).setdefault(
            job.actor_id, {'name': queued.actor_name, 'role': queued.actor_role})
    job.status, job.reason = status, reason
    if status == 'sent':
        job.sent_at = await AccessRepository(session).now()
    audit(session, job.actor_id, 'file_delivery', job.id, status, {'reason': reason},
          result={'sent': 'success', 'uncertain': 'unknown', 'expired': 'denied', 'failed': 'failed'}[status],
          correlation_id=queued.correlation_id if queued else None)


class FileDeliveryWorker:
    def __init__(self, sessions, sender):
        self.sessions, self.sender = sessions, sender

    async def eligible(self, session, job):
        actor = await session.get(User, job.actor_id, populate_existing=True)
        login = await session.get(ApiSession, job.session_digest, populate_existing=True)
        now = await AccessRepository(session).now()
        if (job.expires_at <= now or login is None or login.user_id != job.actor_id
                or login.revoked_at or login.expires_at <= now or actor is None
                or login.access_epoch != actor.access_epoch):
            raise AccessDenied
        return await FileDeliveryService(session).require(actor.telegram_id, job.parameters)

    async def run_one(self):
        async with self.sessions.begin() as s:
            repo = AccessRepository(s)
            await repo.lock_changes()
            now = await repo.now()
            old = select(FileDelivery.id).where(
                FileDelivery.status.in_(TERMINAL), FileDelivery.expires_at < now - timedelta(days=1)).limit(50)
            await s.execute(delete(FileDelivery).where(FileDelivery.id.in_(old)))
            stale = await s.scalar(select(FileDelivery).where(
                FileDelivery.status == 'sending', FileDelivery.expires_at <= now)
                .order_by(FileDelivery.id).with_for_update(skip_locked=True).limit(1))
            if stale is not None:
                await finish(s, stale, 'uncertain', 'delivery_uncertain')
                return True
            job = await s.scalar(select(FileDelivery).where(FileDelivery.status == 'pending')
                .order_by(FileDelivery.id).with_for_update(skip_locked=True).limit(1))
            if job is None:
                return False
            try:
                actor = await self.eligible(s, job)
            except (AccessDenied, InvalidAction):
                await finish(s, job, 'expired', 'access_or_expiry')
                return True
            identifier, chat, parameters = job.id, actor.telegram_id, job.parameters
            job.status = 'sending'
        # No global lock or intent row lock across workbook assembly.
        try:
            async with self.sessions.begin() as s:
                s.info['audit_source'] = 'system'
                data, name = await artifact(s, chat, parameters)
                await AccessRepository(s).lock_changes()
                job = await s.get(FileDelivery, identifier, with_for_update=True)
                if job is None or job.status != 'sending':
                    return True
                try:
                    await self.eligible(s, job)
                except (AccessDenied, InvalidAction):
                    await finish(s, job, 'expired', 'access_or_expiry')
                    return True
        except (AccessDenied, InvalidAction) as exc:
            await self.ack(identifier, 'expired' if isinstance(exc, AccessDenied) else 'failed',
                           'access_or_expiry' if isinstance(exc, AccessDenied) else 'file_unavailable')
            return True
        try:
            await asyncio.wait_for(self.sender(chat, data, name), timeout=30)
        except Exception:
            await self.ack(identifier, 'uncertain', 'delivery_uncertain')
        else:
            await self.ack(identifier, 'sent')
        return True

    async def ack(self, identifier, status, reason=None):
        async with self.sessions.begin() as s:
            await AccessRepository(s).lock_changes()
            job = await s.get(FileDelivery, identifier, with_for_update=True)
            if job is not None and job.status == 'sending':
                await finish(s, job, status, reason)
