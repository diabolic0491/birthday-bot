import json
from datetime import date
import pytest
from sqlalchemy import select

from app.models import ApiRequest, Role
from tests.test_api import api, client, key
from tests.test_access import register
from tests.test_employees import create


@pytest.mark.parametrize('role',list(Role))
async def test_staff_and_admin_read_boundaries(db,api,role):
    await register(db,10002,role)
    person=await create(db)
    async with client(api,10002) as cli:
        for path in ('/staff/overview','/staff/birthdays','/staff/summary','/staff/employees',
                     f'/staff/employees/{person.id}',f'/staff/employees/{person.id}/wishes','/staff/choices/users'):
            response=await cli.get('/api/v1'+path)
            assert response.status_code==(403 if role==Role.EMPLOYEE else 200),(path,response.text)
        for path in ('/admin/users','/admin/invitations','/admin/choices/employees','/admin/choices/users'):
            response=await cli.get('/api/v1'+path)
            assert response.status_code==(200 if role==Role.ADMIN else 403),(path,response.text)


async def test_employee_writes_versions_and_secret_invitation_replay(db,api):
    async with client(api) as cli:
        headers=key()
        body={'first_name':'Ирина','last_name':'Модельная','birth_day':29,'birth_month':2}
        first=await cli.post('/api/v1/staff/employees',json=body,headers=headers)
        assert first.status_code==200,first.text
        person=first.json()
        assert (await cli.post('/api/v1/staff/employees',json=body,headers=headers)).json()['id']==person['id']
        path=f'/api/v1/staff/employees/{person["id"]}'
        updated=await cli.patch(path,json={'version':person['version'],'department':'Отдел примеров'},headers=key())
        assert updated.status_code==200,updated.text
        assert (await cli.patch(path,json={'version':person['version'],'first_name':'stale'},headers=key())).status_code==409
        assert (await cli.patch(path,json={'version':updated.json()['version'],'is_active':False},headers=key())).status_code==422
        token_key=key()
        invite=await cli.post('/api/v1/admin/invitations',json={'role':'employee','employee_id':person['id']},headers=token_key)
        assert invite.status_code==200,invite.text
        url=invite.json()['url']
        assert (await cli.post('/api/v1/admin/invitations',json={'role':'employee','employee_id':person['id']},headers=token_key)).status_code==409
        async with db.sessions() as session:
            assert url not in json.dumps([row.result for row in await session.scalars(select(ApiRequest))],default=str)


async def test_nested_wishes_check_owner_and_archive_on_replay(db,api):
    first,second=await create(db),await create(db)
    async with client(api) as cli:
        headers=key()
        result=await cli.post(f'/api/v1/staff/employees/{first.id}/wishes',json={'title':'Книга'},headers=headers)
        assert result.status_code==200,result.text
        wish=result.json()
        assert (await cli.get(f'/api/v1/staff/employees/{second.id}/wishes/{wish["id"]}')).status_code==403
        assert (await cli.patch(f'/api/v1/staff/employees/{second.id}/wishes/{wish["id"]}',json={'revision':wish['revision'],'title':'Подмена'},headers=key())).status_code==403
        latest=await cli.get(f'/api/v1/staff/employees/{first.id}')
        assert (await cli.post(f'/api/v1/staff/employees/{first.id}/archive',json={'version':latest.json()['version']},headers=key())).status_code==200
        replay=await cli.post(f'/api/v1/staff/employees/{first.id}/wishes',json={'title':'Книга'},headers=headers)
        assert replay.status_code==403


async def test_self_archive_commits_and_revokes_session(db,api):
    await register(db,10002,Role.ADMIN)
    person=await create(db,telegram_id=10001)
    async with client(api) as cli:
        response=await cli.post(f'/api/v1/staff/employees/{person.id}/archive',json={'version':person.version},headers=key())
        assert response.status_code==200,response.text
        assert (await cli.get('/api/v1/me')).status_code==401
    assert not (await db.employees('get',10002,person.id,private=True)).is_active


async def test_admin_delete_confirmation_keeps_version_and_last_admin(db,api):
    person=await create(db)
    async with client(api) as cli:
        base=f'/api/v1/staff/employees/{person.id}'
        preview=await cli.post(base+'/delete-preview',json={'version':person.version},headers=key())
        assert preview.status_code==200,preview.text
        await db.employees('update',10001,person.id,{'first_name':'Другой'},private=True)
        assert (await cli.post(base+'/delete-confirm',json=preview.json(),headers=key())).status_code==409


async def test_month_projection_uses_selected_year_not_next_occurrence(db,api):
    person=await create(db,birth_day=1,birth_month=1)
    async with client(api) as cli:
        response=await cli.get('/api/v1/staff/birthdays?mode=month&day=2025-01-01')
        assert response.status_code==200,response.text
        assert response.json()['items'][0]['next_birthday']=='2025-01-01'
