"""Explicit allowlisted, immutable business snapshots. Never accepts arbitrary payloads."""
from datetime import date,time,datetime
from decimal import Decimal
from enum import Enum
import uuid
from sqlalchemy.orm.util import identity_key
from app.models import AuditLog,Employee,User,WishlistItem,CorporateEvent,RecipientChat,ReminderSettings,NonworkingDay,Invitation

FIELDS={'first_name','last_name','patronymic','birth_day','birth_month','birth_year','department','position','hired_on','comment','is_active',
        'title','estimated_cost','currency','employee_id','role','enabled','days','extra_workday','authorized',
        'timezone','send_hour','send_minute','leap_policy','day','is_working','starts_on','starts_at','location','annual',
        'cancelled','responsible_id','all_private','linked_user_id','approved_by_id'}
META={'fields','role','active','enabled','timezone','hour','minute','policy','working','count'}
DELIVERY_REASONS = {'access_or_expiry', 'delivery_uncertain', 'file_unavailable'}
MODELS={'employee':Employee,'user':User,'wishlist':WishlistItem,'event':CorporateEvent,'recipient':RecipientChat,'reminders':ReminderSettings,'invitation':Invitation}

def value(v):
    if isinstance(v,Enum):return v.value
    if isinstance(v,(date,time,datetime)):return v.isoformat()
    if isinstance(v,Decimal):return str(v)
    if v is None or type(v) in (str,int,bool):return v
    if isinstance(v,list):return [value(x) for x in v if type(x) in (str,int,bool)]
    return None

def snapshot(row):
    return {f:value(getattr(row,f)) for f in FIELDS if hasattr(row,f)} if row else None

def safe_name(data):
    if not data:return None
    if data.get('first_name') or data.get('last_name'):return f"{data.get('first_name','')} {data.get('last_name','')}".strip()[:220]
    return str(data['title'])[:220] if data.get('title') else None

def record(session,actor_id,entity,entity_id,action,details=None,collection_id=None,*,before=None,after=None,object_name=None,result='success',correlation_id=None):
    actor=session.info.get('audit_actors',{}).get(actor_id,{})
    model=MODELS.get(entity)
    row=session.identity_map.get(identity_key(model,int(entity_id))) if model and str(entity_id).isdigit() else None
    if after is None and action!='deleted':after=snapshot(row)
    # New rows get only allowlisted details; old rows are never rewritten/backfilled.
    data={k:value(v) for k,v in (details or {}).items() if k in META}
    if entity == 'file_delivery' and (details or {}).get('reason') in DELIVERY_REASONS:
        data['reason'] = details['reason']
    if before is not None or after is not None:
        data['before']={k:value(v) for k,v in (before or {}).items() if k in FIELDS} if before is not None else None
        data['after']={k:value(v) for k,v in (after or {}).items() if k in FIELDS} if after is not None else None
    if collection_id is not None or entity in {'collection','participant','contribution'}:
        data=details or {} # Retain financial history exactly; excluded by all active projections.
    correlation=correlation_id or session.info.setdefault('audit_correlation',str(uuid.uuid4()))
    entry=AuditLog(actor_id=actor_id,entity=entity,entity_id=str(entity_id),action=action,details=data,collection_id=collection_id,
        actor_name=actor.get('name'),actor_role=actor.get('role'),object_name=object_name or safe_name(after) or safe_name(before),
        source=session.info.get('audit_source','unknown'),correlation_id=correlation,result=result)
    session.add(entry)
    return entry
