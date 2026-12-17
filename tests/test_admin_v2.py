import pytest
from sqlalchemy import select
from app.excel import HEADERS,UPDATE_HEADERS,workbook_bytes
from app.models import AuditLog,Role
from app.services.excel import ExcelService
from app.services.audit import AuditService
from app.services.access import AccessDenied,InvalidAction
from tests.test_access import register
from tests.test_employees import create

async def excel(db,method,*args,**kwargs):
    async with db.sessions.begin() as s:return await getattr(ExcelService(s),method)(*args,private=True,**kwargs)

async def test_update_review_preserves_blank_and_checks_version(db):
    person=await create(db,department='Отдел примеров')
    file=workbook_bytes(UPDATE_HEADERS,[[person.id,person.version,'Новое имя']])
    review=await excel(db,'preview_review',10001,file,mode='update')
    assert review['token'] and review['valid']==1
    page=await excel(db,'review',10001,review['review_id'])
    assert page['items'][0]['before']['first_name']==person.first_name
    assert page['items'][0]['after']['department']=='Отдел примеров'
    assert (await db.employees('get',10001,person.id,private=True)).first_name==person.first_name
    await excel(db,'confirm',10001,review['token'])
    latest=await db.employees('get',10001,person.id,private=True)
    assert latest.first_name=='Новое имя' and latest.department=='Отдел примеров'
    stale=await excel(db,'preview_review',10001,file,mode='update')
    assert stale['token'] is None and stale['invalid']==1

async def test_all_rows_review_errors_and_ownership(db):
    await register(db,10002,Role.MANAGER)
    rows=[['Тест'+str(i),'Пример',None,1,1] for i in range(25)]
    rows[23][3]='не число'
    review=await excel(db,'preview_review',10001,workbook_bytes(HEADERS,rows))
    assert review['count']==25 and review['invalid']==1 and review['token'] is None
    page=await excel(db,'review',10001,review['review_id'],page=1)
    assert len(page['items'])==5 and page['items'][3]['errors']
    with pytest.raises(InvalidAction):await excel(db,'review',10002,review['review_id'])

async def test_explicit_clear_and_manager_binding_denied(db):
    await register(db,10002,Role.MANAGER)
    person=await create(db,department='Отдел')
    row=[person.id,person.version]+[None]*11+['отдел']
    review=await excel(db,'preview_review',10002,workbook_bytes(UPDATE_HEADERS,[row]),mode='update')
    assert review['token']
    await excel(db,'confirm',10002,review['token'])
    assert (await db.employees('get',10001,person.id,private=True)).department is None
    current=await db.employees('get',10001,person.id,private=True)
    row=[person.id,current.version]+[None]*11+['telegram_id']
    review=await excel(db,'preview_review',10002,workbook_bytes(UPDATE_HEADERS,[row]),mode='update')
    assert review['token'] is None

async def test_roundtrip_compatible_export_does_not_duplicate(db):
    person=await create(db,department='Тест',hired_on=__import__('datetime').date(2026,1,1))
    content=await excel(db,'export',10001,'employees',compatible=True)
    from openpyxl import load_workbook
    from io import BytesIO
    assert load_workbook(BytesIO(content)).active['K2'].value=='01.01.2026'
    review=await excel(db,'preview_review',10001,content,mode='update')
    assert review['valid']==1,review
    await excel(db,'confirm',10001,review['token'])
    people,total=await db.employees('search',10001,private=True,status='all')
    assert total==1 and people[0].id==person.id

async def test_audit_snapshots_are_historical_and_safe(db):
    actor=await create(db,first_name='Автор',telegram_id=10001)
    person=await create(db,first_name='Старое')
    async with db.sessions.begin() as s:
        from app.services.employees import EmployeeService
        s.info['audit_source']='miniapp'
        await EmployeeService(s).update(10001,person.id,{'first_name':'Новое'},private=True)
    await db.employees('update',10001,actor.id,{'first_name':'Переименован'},private=True)
    async with db.sessions() as s:
        result=await AuditService(s).action_rows(10001,private=True,entity='employee',action='updated')
        row=next(r for r in result['items'] if r['entity_id']==str(person.id))
        assert row['actor_name'].startswith('Автор') and row['source']=='miniapp'
        assert row['details']['before']['first_name']=='Старое'
        assert row['details']['after']['first_name']=='Новое'
        assert row['correlation_id']

async def test_file_delivery_single_sender_and_current_session(db):
    from app.services.file_delivery import FileDeliveryService,FileDeliveryWorker
    from app.services.reminders import ReminderService
    from app.models import ApiSession
    from datetime import timedelta
    from unittest.mock import AsyncMock
    async with db.sessions.begin() as s:
        from app.repositories.access import AccessRepository
        actor=await AccessRepository(s).user(10001)
        await ReminderService(s).started(10001,private=True)
        now=await AccessRepository(s).now()
        login=ApiSession(digest='a'*64,user_id=actor.id,access_epoch=actor.access_epoch,expires_at=now+timedelta(minutes=30))
        s.add(login);await s.flush()
        identifier=await FileDeliveryService(s).queue(10001,login,{'kind':'template','mode':'create'})
    sender=AsyncMock()
    worker=FileDeliveryWorker(db.sessions,sender)
    assert await worker.run_one()
    assert not await worker.run_one()
    assert sender.await_count==1
    assert sender.call_args.args[0]==10001
    assert sender.call_args.args[2].startswith('birthdai-template-')
    async with db.sessions() as s:
        row=await FileDeliveryService(s).get(10001,identifier)
        assert row.status=='sent' and row.sent_at
        event=await s.scalar(select(AuditLog).where(AuditLog.entity=='file_delivery',AuditLog.action=='sent'))
        assert event.actor_role=='admin' and event.actor_name and event.source=='system'

async def test_file_delivery_rechecks_revoked_session_without_send(db):
    from app.services.file_delivery import FileDeliveryService,FileDeliveryWorker
    from app.services.reminders import ReminderService
    from app.models import ApiSession
    from datetime import timedelta
    from unittest.mock import AsyncMock
    from app.repositories.access import AccessRepository
    async with db.sessions.begin() as s:
        actor=await AccessRepository(s).user(10001)
        await ReminderService(s).started(10001,private=True)
        now=await AccessRepository(s).now()
        login=ApiSession(digest='b'*64,user_id=actor.id,access_epoch=actor.access_epoch,expires_at=now+timedelta(minutes=30))
        s.add(login);await s.flush()
        await FileDeliveryService(s).queue(10001,login,{'kind':'template'})
        login.revoked_at=now
    sender=AsyncMock()
    assert await FileDeliveryWorker(db.sessions,sender).run_one()
    sender.assert_not_called()

async def test_new_api_boundaries_and_no_credentials_in_audit(db,api):
    from tests.test_api import client,key
    await register(db,10002,Role.MANAGER)
    async with client(api,10002) as cli:
        for path in ['/admin/audit','/admin/audit/1','/admin/notification-log','/admin/excel/export/wishes','/admin/excel/export/audit']:
            assert (await cli.get('/api/v1'+path)).status_code==403
        response=await cli.post('/api/v1/staff/file-deliveries',json={'kind':'audit'},headers=key())
        assert response.status_code==403
    async with client(api) as cli:
        records=(await cli.get('/api/v1/admin/audit?entity=security&result=denied')).json()['items']
        assert records and all(r['result']=='denied' for r in records)
        import json
        text=json.dumps(records)
        assert 'Bearer ' not in text and 'init_data' not in text and 'synthetic_test_token' not in text

from tests.test_api import api

async def test_migration_preserves_legacy_unknown_audit_and_immutability(db):
    import asyncio
    from alembic import command
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError
    await asyncio.to_thread(command.downgrade,db.config,'0009_miniapp')
    async with db.engine.begin() as conn:
        identifier=await conn.scalar(text("INSERT INTO audit_logs(entity,entity_id,action,details) VALUES ('employee','123','updated','{}') RETURNING id"))
    await asyncio.to_thread(command.upgrade,db.config,'head')
    async with db.sessions() as s:
        row=await AuditService(s).detail(10001,identifier,private=True)
        assert row['actor_name'] is None and row['actor_role'] is None and row['source']=='unknown'
        assert row['object_name'] is None and row['correlation_id'] is None
    with pytest.raises(DBAPIError):
        async with db.engine.begin() as conn:await conn.execute(text('DELETE FROM audit_logs WHERE id=:id'),{'id':identifier})

async def test_exports_filters_and_formula_literal_audit(db):
    from io import BytesIO
    from openpyxl import load_workbook
    from datetime import date
    person=await create(db,department='Отдел А',hired_on=date(2026,1,1))
    await db.wishlists('create',10001,{'title':'=1+1'},employee_id=person.id,private=True)
    content=await excel(db,'export',10001,'wishes',department='Отдел А',start=date(2020,1,1),end=date(2030,1,1))
    rows=list(load_workbook(BytesIO(content)).active.values)
    assert len(rows)==2 and rows[1][4]=='=1+1'
    assert load_workbook(BytesIO(content)).active['E2'].data_type=='s'
    content=await excel(db,'export',10001,'employees',department='Другое',compatible=True)
    assert len(list(load_workbook(BytesIO(content)).active.values))==1
    content=await excel(db,'export',10001,'audit')
    assert 'До' in list(load_workbook(BytesIO(content)).active.values)[0]

async def test_bot_and_miniapp_share_audit_contract(db):
    from app.handlers.common import execute
    from tests.test_handlers import message_update,telegram
    # The legacy chat projection remains datetime-based and contains no details.
    person=await create(db)
    async with db.sessions.begin() as s:
        from app.services.employees import EmployeeService
        s.info['audit_source']='bot'
        await EmployeeService(s).update(10001,person.id,{'department':'Бот'},private=True)
    async with db.sessions() as s:
        rows=await AuditService(s).journal(10001,private=True)
        assert all(hasattr(r['created_at'],'astimezone') and 'details' not in r for r in rows)
        rows=await AuditService(s).action_rows(10001,private=True,source='bot')
        assert rows['items'] and rows['items'][0]['details']['after']['department']=='Бот'

async def test_notification_details_use_safe_reason_and_actual_recipient(db):
    from app.services.notifications import NotificationPlanner
    from app.repositories.access import AccessRepository
    from zoneinfo import ZoneInfo
    async with db.sessions() as s:today=(await AccessRepository(s).now()).astimezone(ZoneInfo('Europe/Minsk')).date()
    await create(db,first_name='Получатель',birth_day=today.day,birth_month=today.month,telegram_id=10001)
    await db.reminders('started',10001,private=True)
    async with db.sessions.begin() as s:await NotificationPlanner(s).plan()
    async with db.sessions() as s:
        data=await AuditService(s).deliveries(10001,private=True)
        assert data['items']
        assert data['items'][0]['recipient_name'].startswith('Получатель')
        assert data['items'][0]['attempts']==0 and data['items'][0]['sent_at'] is None

async def test_manager_update_preview_does_not_expose_telegram_binding(db):
    await register(db,10002,Role.MANAGER)
    person=await create(db,telegram_id=10001)
    content=workbook_bytes(UPDATE_HEADERS,[[person.id,person.version,'Тест']])
    result=await excel(db,'preview_review',10002,content,mode='update')
    page=await excel(db,'review',10002,result['review_id'])
    assert 'telegram_id' not in page['items'][0]['before']
    assert 'telegram_id' not in page['items'][0]['after']
