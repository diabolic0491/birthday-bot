from datetime import datetime,time,timedelta,timezone,date
from zoneinfo import ZoneInfo
from sqlalchemy import select,or_,and_,not_,func,cast,String
from sqlalchemy.orm import aliased
from app.models import AuditLog,Role,NotificationLog,RecipientChat,User,Employee,CorporateEvent
from app.repositories.access import AccessRepository
from app.services.access import AccessService,InvalidAction
from app.services.reminders import ReminderService
from app.audit import FIELDS,META,value
from app.dates import format_date

ENTITIES={'employee','user','invitation','wishlist','event','recipient','reminders','calendar','import','export','security','file_delivery'}
REASONS={'ux_v2_policy','delivery_uncertain','telegram_rejected','telegram_api_error','unexpected_sender_error','employee_inactive','recipient_ineligible','birthday_changed','schedule_changed','expired','not_due','attempts_exhausted','event_cancelled','event_changed','recipient_changed','rate_limited'}

class AuditService:
    def __init__(self,session):self.session=session
    async def authorize(self,actor_id,private):
        return await AccessService(AccessRepository(self.session)).require(actor_id,private=private,roles={Role.ADMIN})
    async def _zone(self):return ZoneInfo((await ReminderService(self.session).repo.settings()).timezone)
    def stamp(self,value,zone):
        if value is None:return None
        local=value.astimezone(zone)
        return format_date(local.date())+f' {local:%H:%M:%S}'
    async def _filters(self,query,model,*,q='',start=None,end=None,actor=None,action=None,entity=None,result=None,source=None,entity_id=None,extra=()):
        if len(q)>100 or (start and end and start>end) or (actor is not None and not 0<actor<2**31):raise InvalidAction
        zone=await self._zone()
        column=model.created_at if model is AuditLog else model.due_at
        if start:query=query.where(column>=datetime.combine(start,time.min,zone).astimezone(timezone.utc))
        if end:
            if end.year==9999:raise InvalidAction
            query=query.where(column<datetime.combine(end+timedelta(days=1),time.min,zone).astimezone(timezone.utc))
        if model is AuditLog:
            if entity_id is not None:
                if not isinstance(entity_id,str) or not 1<=len(entity_id)<=80:raise InvalidAction
                query=query.where(model.entity_id==entity_id)
            if actor:query=query.where(model.actor_id==actor)
            if action:query=query.where(model.action==action)
            if entity:query=query.where(model.entity==entity)
            if result:query=query.where(model.result==result)
            if source:query=query.where(model.source==source)
            columns=[model.actor_name,model.object_name,model.action,model.entity,model.entity_id,cast(model.actor_id,String),model.correlation_id]
        else:
            if actor:query=query.where(RecipientChat.user_id==actor)
            if action:query=query.where(model.kind==action)
            if entity:
                if entity.isascii() and entity.isdigit() and 0<int(entity)<2**31:query=query.where(or_(model.event_id==int(entity),model.employee_id==int(entity)))
                else:query=query.where(model.event_key==entity)
            if result:query=query.where(model.status==result)
            columns=[Employee.first_name,Employee.last_name,CorporateEvent.title,model.kind,model.status,model.event_key,cast(model.recipient_id,String)]
        columns.extend(extra)
        if q:query=query.where(or_(*(func.lower(c).contains(q.lower(),autoescape=True) for c in columns)))
        return query
    @staticmethod
    def visible():
        return and_(AuditLog.collection_id.is_(None),AuditLog.entity.in_(ENTITIES),not_(and_(AuditLog.entity=='export',AuditLog.entity_id.in_(['collections','report']))))
    async def action_rows(self,actor_id,*,private,page=0,limit=20,**filters):
        await self.authorize(actor_id,private)
        if type(page)is not int or not 0<=page<=10000 or limit not in {10,20,10001}:raise InvalidAction
        query=await self._filters(select(AuditLog).where(self.visible()),AuditLog,**filters)
        rows=list(await self.session.scalars(query.order_by(AuditLog.id.desc()).offset(page*limit).limit(limit+1)))
        zone=await self._zone()
        return dict(items=[self.project(row,zone) for row in rows[:limit]],page=page,has_more=len(rows)>limit)
    def project(self,row,zone):
        details={k:value(v) for k,v in row.details.items() if k in META}
        if row.entity == 'file_delivery':
            from app.audit import DELIVERY_REASONS
            if row.details.get('reason') in DELIVERY_REASONS:
                details['reason'] = row.details['reason']
        for key in ('before','after'):
            if key in row.details:
                details[key]={k:(format_date(date.fromisoformat(v)) if k in {'hired_on','starts_on','day'} and isinstance(v,str) else value(v)) for k,v in row.details[key].items() if k in FIELDS} if isinstance(row.details[key],dict) else None
        return dict(id=row.id,actor_id=row.actor_id,actor_name=row.actor_name,actor_role=row.actor_role,
            entity=row.entity,entity_id=row.entity_id,object_name=row.object_name,action=row.action,result=row.result,
            source=row.source,correlation_id=row.correlation_id,created_at=row.created_at.isoformat(),
            display_date=self.stamp(row.created_at,zone),details=details)
    async def detail(self,actor_id,identifier,*,private):
        await self.authorize(actor_id,private)
        if type(identifier) is not int or not 0<identifier<2**31:raise InvalidAction
        row=await self.session.scalar(select(AuditLog).where(self.visible(),AuditLog.id==identifier))
        if row is None:raise InvalidAction
        return self.project(row,await self._zone())
    async def journal(self,actor_id,*,private,page=0):
        items=(await self.action_rows(actor_id,private=private,page=page,limit=10))['items']
        return [{k:(datetime.fromisoformat(r[k]) if k=='created_at' else r[k]) for k in ('id','actor_id','entity','entity_id','action','created_at')} for r in items]
    async def deliveries(self,actor_id,*,private,page=0,**filters):
        await self.authorize(actor_id,private)
        if type(page)is not int or not 0<=page<=10000:raise InvalidAction
        recipient_user=aliased(User); recipient_person=aliased(Employee)
        query=(select(NotificationLog,Employee,CorporateEvent,RecipientChat,recipient_person).join(RecipientChat,RecipientChat.id==NotificationLog.recipient_id)
            .outerjoin(recipient_user,recipient_user.id==RecipientChat.user_id).outerjoin(recipient_person,recipient_person.id==recipient_user.employee_id)
            .outerjoin(Employee,Employee.id==NotificationLog.employee_id).outerjoin(CorporateEvent,CorporateEvent.id==NotificationLog.event_id)
            .where(NotificationLog.collection_id.is_(None),NotificationLog.kind.in_(['birthday','event','monthly_summary']),RecipientChat.kind=='private'))
        query=await self._filters(query,NotificationLog,extra=[recipient_person.first_name,recipient_person.last_name],**filters)
        rows=(await self.session.execute(query.order_by(NotificationLog.id.desc()).offset(page*20).limit(21))).all()
        zone=await self._zone();items=[]
        for row,person,event,recipient,recipient_owner in rows[:20]:
            items.append(dict(id=row.id,kind=row.kind,event_id=row.event_id,employee_id=row.employee_id,
                object_name=(f'{person.first_name} {person.last_name}' if person else event.title if event else None),
                recipient_id=recipient.id,recipient_user_id=recipient.user_id,recipient_name=(f'{recipient_owner.first_name} {recipient_owner.last_name}' if recipient_owner else None),due_at=row.due_at.isoformat(),sent_at=row.sent_at.isoformat() if row.sent_at else None,
                scheduled_display=self.stamp(row.due_at,zone),sent_display=self.stamp(row.sent_at,zone),status=row.status,
                attempts=row.attempts,reason=row.last_error if row.last_error in REASONS else None,uncertain=row.uncertain,audit_id=None))
        return dict(items=items,page=page,has_more=len(rows)>20)
