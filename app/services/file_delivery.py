"""Short-lived private document intents, consumed by the existing bot scheduler."""
import asyncio
from datetime import timedelta,date
from zoneinfo import ZoneInfo
from sqlalchemy import select,update,or_,and_
from app.models import FileDelivery,ApiSession,User,Role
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
        # Validate/build once before scheduling; no file body is retained in audit or intent.
        await artifact(self.session,telegram_id,parameters)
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

class FileDeliveryWorker:
    def __init__(self,sessions,sender):self.sessions=sessions;self.sender=sender
    async def run_one(self):
        async with self.sessions.begin() as s:
            s.info["audit_source"]="system"
            # Keep the existing global-access -> intent-row lock order (also used by session GC).
            await AccessRepository(s).lock_changes()
            now=await AccessRepository(s).now()
            # Uncertain attempts are terminal: never automatically send the document twice.
            await s.execute(update(FileDelivery).where(FileDelivery.status=='sending',FileDelivery.expires_at<=now).values(status='uncertain',reason='delivery_uncertain'))
            job=await s.scalar(select(FileDelivery).where(FileDelivery.status=='pending').order_by(FileDelivery.id).with_for_update(skip_locked=True).limit(1))
            if job is None:return False
            identifier=job.id
            try:
                service=FileDeliveryService(s);actor=await s.get(User,job.actor_id,populate_existing=True)
                login=await s.get(ApiSession,job.session_digest,populate_existing=True)
                if job.expires_at<=now or login is None or login.user_id!=job.actor_id or login.revoked_at or login.expires_at<=now or actor is None or login.access_epoch!=actor.access_epoch:raise AccessDenied
                await service.require(actor.telegram_id,job.parameters)
                data,name=await artifact(s,actor.telegram_id,job.parameters)
                actor_snapshot=dict(s.info.get('audit_actors',{}))
                chat=actor.telegram_id;job.status='sending'
            except (AccessDenied,InvalidAction):
                job.status='expired';job.reason='access_or_expiry';return True
        try:
            await asyncio.wait_for(self.sender(chat,data,name),timeout=30)
            status,reason='sent',None
        except Exception:
            status,reason='uncertain','delivery_uncertain'
        async with self.sessions.begin() as s:
            job=await s.get(FileDelivery,identifier,with_for_update=True)
            if job is not None and job.status=='sending':
                job.status=status;job.reason=reason
                if status=='sent':job.sent_at=await AccessRepository(s).now()
                s.info['audit_source']='system'
                s.info['audit_actors']=actor_snapshot
                audit(s,job.actor_id,'file_delivery',job.id,status,result=('success' if status=='sent' else 'unknown'))
        return True
