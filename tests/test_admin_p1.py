from datetime import date
import pytest
from sqlalchemy import event, select
from app.models import Employee, Role, User
from app.services.access import AccessDenied, InvalidAction
from app.services.dashboard import DashboardService
from tests.test_access import register
from tests.test_api import api, client
from tests.test_employees import create


async def test_employee_filters_sort_duplicates_and_stable_pages(db):
    a = await create(db, first_name='Ольга', last_name='Ааа', department='А', hired_on=date(2025,1,1))
    b = await create(db, first_name='Ольга', last_name='Ааа', department='Б', hired_on=date(2026,1,1))
    c = await create(db, first_name='Другая', last_name='Яяя', department='А')
    await db.employees('set_active',10001,b.id,False,private=True)
    rows,total = await db.employees('search',10001,private=True,status='all',department='А',sort='name_desc')
    assert total == 2 and [p.id for p in rows] == [c.id,a.id]
    rows,total = await db.employees('search',10001,private=True,status='all',sort='hired')
    assert [p.id for p in rows] == [b.id,a.id,c.id]
    rows,total = await db.employees('search',10001,private=True,duplicates=True)
    assert total == 1 and rows[0].id == a.id  # Archive participates in matching, filter still active.
    rows,total = await db.employees('search',10001,private=True,status='all',duplicates=True)
    assert {p.id for p in rows} == {a.id,b.id}
    assert (await db.employees('search',10001,private=True,query='%'))[1] == 0
    assert await db.employees('departments',10001,private=True) == ['А','Б']
    for _ in range(10): await create(db,first_name='Одинаковое',last_name='Имя')
    first,_ = await db.employees('search',10001,private=True,query='Одинаковое')
    second,_ = await db.employees('search',10001,private=True,query='Одинаковое',page=1)
    assert len(first)==8 and len(second)==2 and not ({p.id for p in first}&{p.id for p in second})


@pytest.mark.parametrize('kwargs',[{'sort':'id; DROP TABLE users'}, {'department':'x'*201}, {'duplicates':'yes'}])
async def test_filters_validated_in_service(db,kwargs):
    with pytest.raises(InvalidAction): await db.employees('search',10001,private=True,**kwargs)


async def test_dashboard_scoped_counts_and_no_finance(db):
    await register(db,10002,Role.MANAGER)
    await register(db,10003)
    async with db.sessions() as s:
        from app.services.miniapp import MiniAppService
        actor=await s.scalar(select(User).where(User.telegram_id==10001))
        today,_=await MiniAppService(s,actor).today()
    person = await create(db,birth_day=today.day,birth_month=today.month)
    archived = await create(db,first_name='Архив')
    await db.employees('set_active',10001,archived.id,False,private=True)
    async with db.sessions() as s:
        admin=await DashboardService(s).overview(10001,private=True)
        manager=await DashboardService(s).overview(10002,private=True)
        assert admin['active']==1 and admin['archived']==1 and admin['empty_wishes']==1
        assert admin['birthdays_7']==admin['birthdays_30']==1 and admin['unconnected']==1
        assert 'unconnected' not in manager and manager['notification_errors'] is None
        assert not any('collection' in k or 'money' in k for k in admin)
        with pytest.raises(AccessDenied): await DashboardService(s).overview(10003,private=True)
        with pytest.raises(AccessDenied): await DashboardService(s).overview(10001,private=False)
    await db.wishlists('create',10001,{'title':'Подарок'},employee_id=person.id,private=True)
    async with db.sessions() as s:
        assert (await DashboardService(s).overview(10001,private=True))['empty_wishes']==0


@pytest.mark.parametrize('path',['/staff/dashboard','/staff/employee-departments','/staff/employees?duplicates=true','/admin/audit?entity=employee&entity_id=1'])
async def test_employee_denied_new_reads(db,api,path):
    await register(db,10003)
    async with client(api,10003) as cli:
        r=await cli.get('/api/v1'+path)
        assert r.status_code==403 and 'items' not in r.text


async def test_exact_employee_history_admin_only(db,api):
    await register(db,10002,Role.MANAGER)
    a=await create(db,first_name='Первый')
    b=await create(db,first_name='Другой')
    await db.employees('update',10001,a.id,{'department':'История'},private=True)
    async with client(api) as cli:
        r=await cli.get(f'/api/v1/admin/audit?entity=employee&entity_id={a.id}')
        assert r.status_code==200
        rows=r.json()['items']
        assert len(rows)==2 and all(r['entity_id']==str(a.id) for r in rows)
        assert rows[0]['details']['after']['department']=='История'
    async with client(api,10002) as cli:
        assert (await cli.get(f'/api/v1/admin/audit?entity=employee&entity_id={a.id}')).status_code==403
        assert (await cli.get('/api/v1/staff/dashboard')).json()['unconnected'] is None
        assert (await cli.get('/api/v1/staff/employees?sort=unsafe')).status_code==422


async def test_employee_page_queries_do_not_grow_per_row(db,api):
    for i in range(9): await create(db,first_name='Пример'+str(i))
    statements=[]
    def count(conn,cursor,statement,*args): statements.append(statement)
    event.listen(db.engine.sync_engine,'before_cursor_execute',count)
    try:
        async with client(api) as cli:
            statements.clear()
            full=await cli.get('/api/v1/staff/employees')
            full_count=len(statements)
            statements.clear()
            tail=await cli.get('/api/v1/staff/employees?page=1')
            assert full.status_code==tail.status_code==200
            assert len(full.json()['items'])==8 and len(tail.json()['items'])==1
            assert full.json()['total']==9 and full_count==len(statements)
    finally: event.remove(db.engine.sync_engine,'before_cursor_execute',count)


async def test_new_reads_recheck_revocation_and_archive(db,api):
    await register(db,10002,Role.MANAGER)
    p=await create(db,telegram_id=10002)
    async with client(api,10002) as cli:
        assert (await cli.get('/api/v1/staff/dashboard')).status_code==200
        await db.employees('set_active',10001,p.id,False,private=True)
        for path in ['/staff/dashboard','/staff/employee-departments','/staff/employees?duplicates=true']:
            assert (await cli.get('/api/v1'+path)).status_code in {401,403}
