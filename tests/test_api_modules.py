from datetime import date
import pytest
from sqlalchemy import select
from app.models import Role, ApiRequest
from app.excel import HEADERS, workbook_bytes
from tests.test_api import api, client, key
from tests.test_access import register

@pytest.mark.parametrize('role',list(Role))
async def test_module_boundaries_and_finance_remains_absent(db,api,role):
    await register(db,10002,role)
    async with client(api,10002) as cli:
        for path in ('/staff/calendar','/staff/choices/recipients','/staff/excel/template'):
            r=await cli.get('/api/v1'+path)
            assert r.status_code==(403 if role==Role.EMPLOYEE else 200),(path,r.text)
        for path in ('/admin/notification-settings','/admin/workdays?year=2026','/admin/journal','/admin/excel/export/employees'):
            r=await cli.get('/api/v1'+path)
            assert r.status_code==(200 if role==Role.ADMIN else 403),(path,r.text)
        assert (await cli.get('/api/v1/collections')).status_code==404
        assert (await cli.get('/api/v1/admin/excel/export/collections')).status_code in (400,403)
        assert (await cli.post('/api/v1/staff/events',json={'title':'Недоступно','starts_on':'2026-12-10'},headers=key())).status_code==(403 if role==Role.EMPLOYEE else 200)
        for path,body in [('/me/notifications',{'enabled':True,'days':[0]}),('/admin/recipients/10002',{'enabled':True}),('/admin/workdays',{'day':'2026-12-10','working':False})]:
            if role==Role.EMPLOYEE:
                assert (await cli.put('/api/v1'+path,json=body,headers=key())).status_code==403

async def test_event_versions_idempotency_recipient_policy_and_calendar(db,api):
    await register(db,10002)
    async with client(api) as cli:
        body={'title':'Встреча','starts_on':'2026-12-11','starts_at':'09:30','annual':True}
        headers=key()
        first=await cli.post('/api/v1/staff/events',json=body,headers=headers)
        assert first.status_code==200,first.text
        event=first.json();path=f'/api/v1/staff/events/{event["id"]}'
        assert (await cli.post('/api/v1/staff/events',json=body,headers=headers)).json()['id']==event['id']
        changed=await cli.put(path,json=body|{'title':'Другое','version':event['version']},headers=key())
        assert changed.status_code==200,changed.text
        assert (await cli.put(path,json=body|{'version':event['version']},headers=key())).status_code==409
        assert (await cli.put(path,json=body|{'version':changed.json()['version'],'responsible':'10002'},headers=key())).status_code==403
        result=await cli.get('/api/v1/staff/calendar?day=2026-12-01')
        assert result.status_code==200,result.text
        data=result.json();assert len(data['days'])==31
        assert data['days'][10]['has_event'] and data['days'][10]['weekday']==4
        assert '11.12.2026' in data['entries'][0]['display_date']
        assert (await cli.post(path+'/cancel',json={'version':changed.json()['version']},headers=key())).status_code==200
        assert (await cli.get(path)).status_code==400

async def test_settings_conflict_no_start_simulation_and_workday(db,api):
    await register(db,10002,Role.MANAGER)
    async with client(api) as cli:
        assert (await cli.put('/api/v1/admin/recipients/10002',json={'enabled':True},headers=key())).status_code==400
        settings=(await cli.get('/api/v1/admin/notification-settings')).json()
        assert (await cli.put('/api/v1/admin/notification-settings',json=settings|{'hour':10},headers=key())).status_code==200
        assert (await cli.put('/api/v1/admin/notification-settings',json=settings,headers=key())).status_code==409
        assert (await cli.put('/api/v1/admin/workdays',json={'day':'2026-12-12','working':True},headers=key())).status_code==200
        rows=(await cli.get('/api/v1/staff/calendar?day=2026-12-01')).json()['days']
        assert rows[11]['working'] is True
    async with client(api,10002) as cli:
        assert (await cli.get('/api/v1/me/notifications')).status_code==400

async def test_excel_real_preview_resume_confirm_and_secret_storage(db,api):
    content=workbook_bytes(HEADERS,[['Синтетика','Примерова',None,15,6]])
    async with client(api) as cli:
        headers=key()
        first=await cli.post('/api/v1/staff/excel/import/preview',files={'file':('example.xlsx',content)},headers=headers)
        assert first.status_code==200,first.text
        preview=first.json();assert preview['token'] and not preview['errors']
        assert (await cli.post('/api/v1/staff/excel/import/preview',files={'file':('example.xlsx',content)},headers=headers)).status_code==409
        resumed=await cli.post('/api/v1/staff/excel/import/resume',headers=key())
        assert resumed.status_code==200,resumed.text
        token=resumed.json()['token'];assert token!=preview['token']
        assert (await cli.post('/api/v1/staff/excel/import/confirm',json={'token':preview['token']},headers=key())).status_code==400
        confirmation=key()
        r=await cli.post('/api/v1/staff/excel/import/confirm',json={'token':token},headers=confirmation)
        assert r.status_code==200 and r.json()['count']==1,r.text
        assert (await cli.post('/api/v1/staff/excel/import/confirm',json={'token':token},headers=confirmation)).json()['count']==1
        async with db.sessions() as session:
            for row in await session.scalars(select(ApiRequest)):
                assert token not in str(row.result) and preview['token'] not in str(row.result)

async def test_import_confirmation_is_actor_bound(db,api):
    await register(db,10002,Role.MANAGER)
    async with client(api) as cli:
        result=await cli.post('/api/v1/staff/excel/import/preview',files={'file':('example.xlsx',workbook_bytes(HEADERS,[['Тест','Пример',None,1,1]]))},headers=key())
        token=result.json()['token']
    async with client(api,10002) as cli:
        assert (await cli.post('/api/v1/staff/excel/import/confirm',json={'token':token},headers=key())).status_code==400

async def test_profile_preview_has_no_side_effect_and_rejects_bad_date(db,api):
    await register(db,10002)
    async with client(api,10002) as cli:
        body={'first_name':'Анна','last_name':'Модельная','birth_day':29,'birth_month':2}
        result=await cli.post('/api/v1/me/profile/preview',json=body)
        assert result.status_code==200 and result.json()['weekday_ru'],result.text
        assert (await cli.get('/api/v1/me/profile')).json() is None
        assert (await cli.post('/api/v1/me/profile/preview',json=body|{'birth_day':31})).status_code==400
        assert (await cli.get('/api/v1/config')).json()=={'bot_username':'synthetic_test_bot'}

@pytest.mark.parametrize('role',[Role.EMPLOYEE,Role.MANAGER])
async def test_admin_mutation_boundaries(db,api,role):
    await register(db,10002,role)
    async with client(api,10002) as cli:
        for method,path,body in [('POST','/admin/invitations',{'role':'admin'}),('POST','/admin/invitations/1/revoke',None),
            ('PATCH','/admin/users/10001',{'role':'employee','revision':'x'}),('POST','/staff/employees/1/link',{'telegram_id':'10002','version':1}),
            ('POST','/staff/employees/1/delete-preview',{'version':1}),('POST','/staff/employees/1/delete-confirm',{'token':'x'*24}),
            ('PUT','/admin/notification-settings',{'timezone':'Europe/Minsk','hour':10,'minute':0,'policy':'mar1','revision':'x'}),
            ('PUT','/admin/workdays',{'day':'2026-12-10','working':False}),('PUT','/admin/recipients/10002',{'enabled':True})]:
            response=await cli.request(method,'/api/v1'+path,json=body,headers=key())
            assert response.status_code==403,(path,response.text)
