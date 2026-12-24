"""Staff web adapters. Authorization and mutation rules stay in shared services."""
from calendar import monthrange
from datetime import date, timedelta
from typing import Annotated
from zoneinfo import ZoneInfo
import hashlib

from fastapi import APIRouter, File, Query, UploadFile, Form
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import select

from app.api.staff import Staff, Admin
from app.api.schemas import (Page, EventWrite, VersionInput, NotificationWrite, SettingsWrite,
                             AssignWrite, WorkdayWrite, Confirmation)
from app.api.staff_schemas import OkOutput
from app.api.errors import conflict, ApiError
from app.dates import format_date, WEEKDAYS
from app.models import User, Role, RecipientChat
from app.services.access import InvalidAction
from app.services.calendar import CalendarService, month_bounds
from app.services.miniapp import revision
from app.services.excel import ExcelService
from app.services.audit import AuditService

router = APIRouter()

class EntryOutput(BaseModel):
    day: str
    display_date: str
    title: str
    event_id: int | None
    employee_id: int | None
    starts_at: str | None
    location: str | None

class CalendarDay(BaseModel):
    day: str
    number: int
    weekday: int
    display_date: str
    working: bool
    has_birthday: bool
    has_event: bool

class CalendarOutput(BaseModel):
    month: str
    previous: str
    following: str
    title: str
    today: str
    days: list[CalendarDay]
    entries: list[EntryOutput]
    page: int
    has_more: bool

class RecipientOutput(BaseModel):
    id: int
    user: str
    name: str

class EventOutput(BaseModel):
    id: int
    version: int
    title: str
    starts_on: str
    display_date: str
    starts_at: str | None
    location: str | None
    annual: bool
    responsible: str
    responsible_name: str
    recipients: list[int] | None
    audience: list[str]
    days: list[int]

class PreferencesOutput(BaseModel):
    enabled: bool
    days: list[int]
    extra: bool

class SettingsOutput(BaseModel):
    timezone: str
    hour: int
    minute: int
    policy: str
    revision: str

class WorkdayOutput(BaseModel):
    day: str
    display_date: str
    working: bool

class JournalOutput(BaseModel):
    id: int
    display_date: str
    label: str
    status: str

class ImportOutput(BaseModel):
    count: int
    names: list[str]
    errors: list[str]
    token: str | None
    review_id: int | None = None
    valid: int = 0
    invalid: int = 0
    mode: str = "create"

class ImportResult(BaseModel):
    count: int | None

MONTHS=['январь','февраль','март','апрель','май','июнь','июль','август','сентябрь','октябрь','ноябрь','декабрь']

@router.get('/staff/calendar',response_model=CalendarOutput)
async def calendar(ctx: Staff, day: date | None=None, selected: date | None=None,
                   kind: str=Query(default='all',pattern='^(all|birthdays|events)$'),
                   page: int=Query(default=0,ge=0,le=10000)):
    today,policy=await ctx.service.today()
    start,end=month_bounds(day or today)
    if not 2 <= start.year <= 9997:
        raise InvalidAction
    service=CalendarService(ctx.session)
    # view authorizes the actor using the same calendar policy as the chat.
    await service.view(ctx.actor.telegram_id,private=True,day=start)
    entries=await service.entries(start,end,policy,recipient_id=None,staff=True,kind=kind)
    all_entries=entries if kind=='all' else await service.entries(start,end,policy,recipient_id=None,staff=True)
    overrides=await ctx.service.reminders.repo.calendar()
    days=[start+timedelta(days=n) for n in range((end-start).days+1)]
    filtered=[e for e in entries if selected is None or e.day==selected]
    return dict(month=start.isoformat(),previous=(start-timedelta(days=1)).replace(day=1).isoformat(),
        following=(end+timedelta(days=1)).isoformat(),title=f'{MONTHS[start.month-1].capitalize()} {start.year}',today=today.isoformat(),
        days=[dict(day=d.isoformat(),number=d.day,weekday=d.weekday(),display_date=format_date(d),
              working=overrides.get(d,d.weekday()<5),has_birthday=any(e.day==d and e.employee_id for e in all_entries),
              has_event=any(e.day==d and e.event_id for e in all_entries)) for d in days],
        entries=[dict(day=e.day.isoformat(),display_date=format_date(e.day),title=e.title,event_id=e.event_id,
             employee_id=e.employee_id,starts_at=e.starts_at.strftime('%H:%M') if e.starts_at else None,location=e.location)
             for e in filtered[page*10:(page+1)*10]],page=page,has_more=len(filtered)>(page+1)*10)

async def recipient_choices(ctx):
    await ctx.service.require({Role.ADMIN,Role.MANAGER})
    repo=ctx.service.reminders.repo
    rows=await ctx.session.scalars(select(RecipientChat).where(RecipientChat.id.in_(repo.eligible_ids())))
    result=[]
    for r in rows:
        user=await ctx.session.get(User,r.user_id)
        if user.employee_id:
            person=await ctx.service.employee(user.employee_id)
            name=person['first_name']+' '+person['last_name']
        else:
            name='Руководитель без профиля'
        result.append(dict(id=r.id,user=str(user.telegram_id),name=name))
    return result

@router.get('/staff/choices/recipients',response_model=list[RecipientOutput])
async def audience_choices(ctx: Staff):
    return await recipient_choices(ctx)

async def event_detail(ctx,identifier):
    event,audience=await CalendarService(ctx.session).inspect(ctx.actor.telegram_id,identifier,private=True)
    owner=await ctx.session.get(User,event.responsible_id)
    name='Руководитель без профиля'
    if owner.employee_id:
        p=await ctx.service.employee(owner.employee_id)
        name=p['first_name']+' '+p['last_name']
    eligible=await recipient_choices(ctx)
    return dict(id=event.id,version=event.version,title=event.title,starts_on=event.starts_on.isoformat(),
        display_date=format_date(event.starts_on),starts_at=event.starts_at.strftime('%H:%M') if event.starts_at else None,
        location=event.location,annual=event.annual,responsible=str(owner.telegram_id),responsible_name=name,
        recipients=None if event.all_private else list(audience),
        audience=[p['name'] for p in eligible if event.all_private or p['id'] in audience],days=event.days)

@router.get('/staff/events/{identifier}',response_model=EventOutput)
async def event(identifier: int,ctx: Staff):
    return await event_detail(ctx,identifier)

@router.post('/staff/events',response_model=EventOutput)
@router.put('/staff/events/{identifier}',response_model=EventOutput)
async def save_event(data: EventWrite,ctx: Staff,identifier: int | None=None):
    async def action():
        service=CalendarService(ctx.session)
        if identifier:
            old,_=await service.inspect(ctx.actor.telegram_id,identifier,private=True)
            if old.version!=data.version:
                conflict()
        elif data.version is not None:
            conflict()
        payload=data.model_dump(exclude={'version','responsible'})
        if data.responsible:
            payload['responsible']=int(data.responsible)
        result=await service.save(ctx.actor.telegram_id,payload,private=True,identifier=identifier)
        return await event_detail(ctx,result)
    return await ctx.once(data.model_dump(),action)

@router.post('/staff/events/{identifier}/cancel',response_model=OkOutput)
async def cancel_event(identifier: int,data: VersionInput,ctx: Staff):
    async def action():
        service=CalendarService(ctx.session)
        old,_=await service.inspect(ctx.actor.telegram_id,identifier,private=True)
        if old.version!=data.version:
            conflict()
        await service.cancel(ctx.actor.telegram_id,identifier,private=True)
        return {'ok':True}
    return await ctx.once(data.model_dump(),action)

@router.get('/me/notifications',response_model=PreferencesOutput)
async def preferences(ctx: Staff):
    r=await ctx.service.reminders.personal(ctx.actor.telegram_id,private=True)
    return dict(enabled=r.enabled,days=r.days,extra=r.extra_workday)

@router.put('/me/notifications',response_model=OkOutput)
async def save_preferences(data: NotificationWrite,ctx: Staff):
    # Eligibility checked even before idempotent replay.
    await ctx.service.reminders.personal(ctx.actor.telegram_id,private=True)
    async def action():
        await ctx.service.reminders.personal(ctx.actor.telegram_id,private=True,**data.model_dump())
        return {'ok':True}
    return await ctx.once(data.model_dump(),action)

@router.get('/admin/notification-settings',response_model=SettingsOutput)
async def settings(ctx: Admin):
    r=await ctx.service.reminders.configure(ctx.actor.telegram_id,private=True)
    values=dict(timezone=r.timezone,hour=r.send_hour,minute=r.send_minute,policy=r.leap_policy)
    return values|{'revision':revision(values)}

@router.put('/admin/notification-settings',response_model=OkOutput)
async def save_settings(data: SettingsWrite,ctx: Admin):
    async def action():
        if (await settings(ctx))['revision']!=data.revision:
            conflict()
        await ctx.service.reminders.configure(ctx.actor.telegram_id,private=True,**data.model_dump(exclude={'revision'}))
        return {'ok':True}
    return await ctx.once(data.model_dump(),action)

@router.put('/admin/recipients/{identifier}',response_model=OkOutput)
async def assign(identifier: str,data: AssignWrite,ctx: Admin):
    if not identifier.isascii() or not identifier.isdigit() or not 0<int(identifier)<2**63:
        raise InvalidAction
    async def action():
        await ctx.service.reminders.assign(ctx.actor.telegram_id,int(identifier),data.enabled,private=True)
        return {'ok':True}
    return await ctx.once(data.model_dump(),action)

@router.get('/admin/workdays',response_model=Page[WorkdayOutput])
async def workdays(ctx: Admin,year: int=Query(ge=1970,le=9998),page: int=Query(default=0,ge=0,le=10000)):
    rows=await ctx.service.reminders.workdays(ctx.actor.telegram_id,year,private=True,page=page)
    return dict(items=[dict(day=r.day.isoformat(),display_date=format_date(r.day),working=r.is_working) for r in rows],page=page,has_more=len(rows)==20)

@router.put('/admin/workdays',response_model=OkOutput)
async def save_workday(data: WorkdayWrite,ctx: Admin):
    async def action():
        await ctx.service.reminders.workday(ctx.actor.telegram_id,data.day,data.working,private=True)
        return {'ok':True}
    return await ctx.once(data.model_dump(),action)

@router.get('/admin/journal',response_model=Page[JournalOutput])
async def journal(ctx: Admin,kind: str=Query(default='notifications',pattern='^(notifications|audit)$'),page: int=Query(default=0,ge=0,le=10000)):
    zone=ZoneInfo((await ctx.service.reminders.repo.settings()).timezone)
    def stamp(value):
        from datetime import datetime
        if isinstance(value,str):value=datetime.fromisoformat(value)
        value=value.astimezone(zone)
        return format_date(value.date())+f' {value:%H:%M}'
    if kind=='audit':
        rows=await AuditService(ctx.session).journal(ctx.actor.telegram_id,private=True,page=page)
        items=[dict(id=r['id'],display_date=stamp(r['created_at']),label=r['entity'],status=r['action']) for r in rows]
    else:
        rows=await ctx.service.reminders.journal(ctx.actor.telegram_id,private=True,page=page)
        items=[dict(id=r.id,display_date=stamp(r.due_at),label=r.kind,status=r.status) for r in rows]
    return dict(items=items,page=page,has_more=len(rows)==10)

XLSX='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
def file_response(data,name):
    return Response(data,media_type=XLSX,headers={'Content-Disposition':f'attachment; filename="{name}.xlsx"','Cache-Control':'no-store'})

@router.get('/staff/excel/template')
async def template(ctx: Staff,mode: str=Query(default='create',pattern='^(create|update)$')):
    return file_response(await ExcelService(ctx.session).template(ctx.actor.telegram_id,private=True,mode=mode),f'birthdai-template-{(await ctx.service.today())[0].isoformat()}')

@router.get('/admin/excel/export/{kind}')
async def export(kind: str,ctx: Admin,month: date | None=None,status: str=Query(default='all',pattern='^(active|archived|all)$'),
                 department: str=Query(default='',max_length=200),start: date | None=None,end: date | None=None,compatible: bool=False):
    if kind not in {'employees','events','calendar','wishes','audit'}:
        raise InvalidAction
    return file_response(await ExcelService(ctx.session).export(ctx.actor.telegram_id,kind,private=True,month=month,status=status,department=department,start=start,end=end,compatible=compatible),f'birthdai-{kind}-{(await ctx.service.today())[0].isoformat()}')

def import_summary(result):
    if isinstance(result,dict):return result
    count,names,errors,token=result
    return dict(count=count,names=names,errors=errors,token=token)

@router.post('/staff/excel/import/preview',response_model=ImportOutput)
async def import_preview(ctx: Staff,file: Annotated[UploadFile,File()],mode: Annotated[str,Form(pattern='^(create|update)$')]='create'):
    if not file.filename or not file.filename.lower().endswith('.xlsx'):
        raise ApiError(400,'file_type','Выбери файл .xlsx.')
    content=await file.read(2*1024*1024+1)
    await file.close()
    if len(content)>2*1024*1024:
        raise ApiError(413,'too_large','Файл больше 2 МБ.')
    async def action():
        return import_summary(await ExcelService(ctx.session).preview_review(ctx.actor.telegram_id,content,private=True,mode=mode))
    return await ctx.once({'sha256':hashlib.sha256(content).hexdigest(),'mode':mode},action,secret=True)

@router.post('/staff/excel/import/resume',response_model=ImportOutput)
async def import_resume(ctx: Staff):
    async def action():
        return import_summary(await ExcelService(ctx.session).resume_review(ctx.actor.telegram_id,private=True))
    return await ctx.once({},action,secret=True)

@router.post('/staff/excel/import/confirm',response_model=ImportResult)
@router.post('/staff/excel/import/cancel',response_model=ImportResult)
async def import_confirm(data: Confirmation,ctx: Staff):
    async def action():
        count=await ExcelService(ctx.session).confirm(ctx.actor.telegram_id,data.token,private=True,cancel=ctx.request.url.path.endswith('/cancel'))
        return {'count':count}
    return await ctx.once(data.model_dump(),action)

class DatePreview(BaseModel):
    display_date: str

@router.get('/staff/date',response_model=DatePreview)
async def date_preview(day: date,ctx: Staff):
    return {'display_date':format_date(day)}


class ReviewRow(BaseModel):
    number: int
    employee_id: int | None
    before: dict | None
    after: dict | None
    errors: list[str]
class ReviewOutput(ImportOutput):
    items: list[ReviewRow]
    page: int
    has_more: bool

@router.get('/staff/excel/import/review/{identifier}',response_model=ReviewOutput)
async def review_import(identifier: int,ctx: Staff,page: int=Query(default=0,ge=0,le=10000)):
    return await ExcelService(ctx.session).review(ctx.actor.telegram_id,identifier,private=True,page=page)

class AuditEntry(BaseModel):
    id: int
    actor_id: int | None
    actor_name: str | None
    actor_role: str | None
    entity: str
    entity_id: str
    object_name: str | None
    action: str
    result: str
    source: str
    correlation_id: str | None
    created_at: str
    display_date: str
    details: dict

@router.get('/admin/audit',response_model=Page[AuditEntry])
async def audit_entries(ctx: Admin,page: int=Query(default=0,ge=0,le=10000),q: str=Query(default='',max_length=100),
    start: date | None=None,end: date | None=None,actor: int | None=Query(default=None,ge=1),action: str | None=Query(default=None,max_length=40),
    entity: str | None=Query(default=None,max_length=80),result: str | None=Query(default=None,max_length=20),source: str | None=Query(default=None,max_length=20),
    entity_id: str | None=Query(default=None,min_length=1,max_length=80)):
    return await AuditService(ctx.session).action_rows(ctx.actor.telegram_id,private=True,page=page,q=q,start=start,end=end,actor=actor,action=action,entity=entity,result=result,source=source,entity_id=entity_id)

@router.get('/admin/audit/{identifier}',response_model=AuditEntry)
async def audit_entry(identifier: int,ctx: Admin):
    return await AuditService(ctx.session).detail(ctx.actor.telegram_id,identifier,private=True)

class DeliveryEntry(BaseModel):
    id: int
    kind: str
    event_id: int | None
    employee_id: int | None
    object_name: str | None
    recipient_id: int
    recipient_user_id: int | None
    recipient_name: str | None=None
    due_at: str
    sent_at: str | None
    scheduled_display: str
    sent_display: str | None
    status: str
    attempts: int
    reason: str | None
    uncertain: bool
    audit_id: int | None

@router.get('/admin/notification-log',response_model=Page[DeliveryEntry])
async def delivery_entries(ctx: Admin,page: int=Query(default=0,ge=0,le=10000),q: str=Query(default='',max_length=100),
    start: date | None=None,end: date | None=None,actor: int | None=Query(default=None,ge=1),action: str | None=Query(default=None,max_length=40),
    entity: str | None=Query(default=None,max_length=80),result: str | None=Query(default=None,max_length=20)):
    return await AuditService(ctx.session).deliveries(ctx.actor.telegram_id,private=True,page=page,q=q,start=start,end=end,actor=actor,action=action,entity=entity,result=result)


from app.api.schemas import Input
from pydantic import Field,StrictBool
class FileRequest(Input):
    kind: str=Field(pattern='^(template|employees|events|calendar|wishes|audit)$')
    mode: str=Field(default='create',pattern='^(create|update)$')
    status: str=Field(default='all',pattern='^(active|archived|all)$')
    department: str=Field(default='',max_length=200)
    start: date | None=None
    end: date | None=None
    month: date | None=None
    compatible: StrictBool=False
class FileJob(BaseModel):
    id: int
    status: str
    reason: str | None=None

@router.post('/staff/file-deliveries',response_model=FileJob)
async def queue_file(data: FileRequest,ctx: Staff):
    from app.services.file_delivery import FileDeliveryService
    parameters=data.model_dump(mode='json',exclude_none=True)
    if parameters['kind']!='template':parameters.pop('mode')
    service=FileDeliveryService(ctx.session)
    await service.require(ctx.actor.telegram_id,parameters)
    async def action():
        identifier=await service.queue(ctx.actor.telegram_id,ctx.login,parameters)
        return {'id':identifier,'status':'pending'}
    return await ctx.once(parameters,action)

@router.get('/staff/file-deliveries/{identifier}',response_model=FileJob)
async def file_job(identifier: int,ctx: Staff):
    from app.services.file_delivery import FileDeliveryService
    row=await FileDeliveryService(ctx.session).get(ctx.actor.telegram_id,identifier)
    return dict(id=row.id,status=('expired' if row.status=='pending' and row.expires_at<=await ctx.service.employees.access_repo.now() else row.status),reason=row.reason)


@router.delete('/staff/excel/import/review/{identifier}',response_model=OkOutput)
async def cancel_review_import(identifier: int,ctx: Staff):
    async def action():return await ExcelService(ctx.session).cancel_review(ctx.actor.telegram_id,identifier,private=True)
    return await ctx.once({},action)
