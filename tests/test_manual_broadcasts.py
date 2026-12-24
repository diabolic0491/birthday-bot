import asyncio
from datetime import timedelta
import json
from unittest.mock import AsyncMock

import pytest
from aiogram.exceptions import TelegramForbiddenError, TelegramNetworkError
from aiogram.methods import SendMessage
from sqlalchemy import select, update, func
from app.models import (Role, User, ManualBroadcast as Broadcast,
    ManualBroadcastRecipient as Recipient, AuditLog, ApiRequest, NotificationLog)
from app.services.access import AccessDenied, InvalidAction
from app.services.broadcasts import BroadcastService, BroadcastWorker, BroadcastChanged, BroadcastBusy, clean_body
from app.scheduler import NotificationScheduler
from tests.test_access import register
from tests.test_api import api, client, key
from tests.test_employees import create
from tests.test_handlers import callback_update, sent_methods, telegram

TEXT = 'Проверочный текст для внутренней группы сотрудников.'
TEST_IDS = (10001, 10002, 10003)


async def active(db, identifier, role=Role.EMPLOYEE, *, start=True):
    card = await create(db, first_name=f'Имя{identifier}', last_name='Образец')
    user = await register(db, identifier, role, employee_id=card.id)
    if start:
        await db.reminders('started', identifier, private=True)
    return user, card


async def setup(db):
    await db.reminders('started', 10001, private=True)
    a, _ = await active(db, 10002)
    b, _ = await active(db, 10003, Role.MANAGER)
    return a, b


async def call(db, method, *args, actor=10001, private=True):
    async with db.sessions.begin() as s:
        return await getattr(BroadcastService(s), method)(actor, *args, private=private)


async def drain(worker):
    for _ in range(20):
        if not await worker.run_one():
            return
    pytest.fail('queue must terminate')


def test_plain_text_validation():
    assert clean_body('  hello\nworld  ') == 'hello\nworld'
    for value in ('', ' ', 'x'*1001, 'a\x00b', None):
        with pytest.raises(InvalidAction):
            clean_body(value)


async def test_exact_eligible_recipients_and_individual_cancel_all(db, api):
    a, b = await setup(db)
    disabled, _ = await active(db, 10004)
    archived, card = await active(db, 10005)
    await active(db, 10006, start=False)
    await register(db, 10007)  # unfinished employee profile, no valid recipient
    await db.reminders('started', 10007, private=True)
    await create(db, first_name='Без аккаунта')
    await db.call('change_user', 10001, 10004, active=False, private=True)
    await db.employees('set_active', 10001, card.id, False, private=True)
    async with client(api) as cli:
        r = await cli.get('/api/v1/admin/broadcasts/recipients')
        assert r.status_code == 200
        choices = r.json()
        assert {c['name'] for c in choices} == {'Администратор без карточки', 'Имя10002 Образец','Имя10003 Образец'}
        assert all(set(c) == {'id','name'} for c in choices)
        ids = [r['id'] for r in choices]
        assert a.id in ids and b.id in ids
        for bad in ([a.id,a.id], [disabled.id], [archived.id], [99999999], [], [10002]):
            assert (await cli.post('/api/v1/admin/broadcasts/preview',json={'text':TEXT,'recipients':bad},headers=key())).status_code >= 400
        individual = (await cli.post('/api/v1/admin/broadcasts/preview',json={'text':TEXT,'recipients':[a.id]},headers=key())).json()
        assert individual['count']==1 and [r['id'] for r in individual['recipients']]==[a.id]
        worker = BroadcastWorker(db.sessions, AsyncMock())
        assert not await worker.run_one()
        assert (await cli.post(f'/api/v1/admin/broadcasts/{individual["id"]}/cancel',headers=key())).json()['status']=='cancelled'
        r=await cli.post('/api/v1/admin/broadcasts/preview',json={'text':TEXT,'recipients':ids},headers=key())
        assert r.status_code==200,r.text
        preview=r.json()
        assert preview['text']==TEXT and preview['count']==3
        assert (await cli.post(f'/api/v1/admin/broadcasts/{preview["id"]}/confirm',json={'confirmed':False},headers=key())).status_code==400
        confirm_key=key()
        path=f'/api/v1/admin/broadcasts/{preview["id"]}/confirm'
        response=await cli.post(path,json={'confirmed':True},headers=confirm_key)
        assert response.status_code==200,response.text
        assert response.json()['status']=='queued'
        assert (await cli.post(path,json={'confirmed':True},headers=confirm_key)).json()==response.json()
        assert (await cli.post(path,json={'confirmed':True},headers=key())).json()['count']==3
        sender=AsyncMock()
        await drain(BroadcastWorker(db.sessions,sender))
        assert {c.args[0] for c in sender.await_args_list}==set(TEST_IDS)
        assert all(c.args[1]==TEXT for c in sender.await_args_list)
        assert sender.await_count==3
        status=(await cli.get('/api/v1/admin/broadcasts/latest')).json()
        assert status['status']=='finished' and status['sent']==3 and 'text' not in status
        assert (await cli.get(f'/api/v1/admin/broadcasts/{preview["id"]}')).json()==status
        records=(await cli.get('/api/v1/admin/audit?entity=manual_broadcast')).json()['items']
        assert records and all(set(r['details']) == {'count'} for r in records)
        assert TEXT not in json.dumps(records,ensure_ascii=False)
    async with db.sessions() as s:
        assert all(j.body is None for j in await s.scalars(select(Broadcast)))
        assert all(TEXT not in json.dumps(r.result,ensure_ascii=False) for r in await s.scalars(select(ApiRequest)))
        assert await s.scalar(select(func.count()).select_from(NotificationLog))==0


@pytest.mark.parametrize('role',[Role.MANAGER,Role.EMPLOYEE])
async def test_admin_only_every_route_and_chat(db,api,telegram,role):
    actor,_=await active(db,10002,role)
    async with client(api,10002) as cli:
        for method,path,data in [
            ('GET','recipients',None),('GET','latest',None),('GET','1',None),
            ('POST','preview',{'text':TEXT,'recipients':[actor.id]}),
            ('POST','1/confirm',{'confirmed':True}),('POST','1/cancel',None),
        ]:
            response=await cli.request(method,'/api/v1/admin/broadcasts/'+path,json=data,headers=key())
            assert response.status_code==403,(path,response.text)
    bot,dispatcher=telegram
    await dispatcher.feed_update(bot,callback_update(actor=10002,data='ux:broadcast_help::0'))
    assert 'Доступ запрещён' in sent_methods(bot)[-1].text
    with pytest.raises(AccessDenied):
        await call(db,'recipients',private=False)


async def test_preview_confirmation_snapshot_never_expands_and_rate_limit(db):
    a,b=await setup(db)
    first=await call(db,'preview',TEXT,[a.id,b.id])
    # Deselection/new preview cancels the previous draft.
    second=await call(db,'preview',TEXT,[a.id])
    with pytest.raises(BroadcastChanged):
        await call(db,'confirm',first['id'])
    await active(db,10004)
    await call(db,'confirm',second['id'])
    another=await call(db,'preview',TEXT,[b.id])
    with pytest.raises(BroadcastBusy):
        await call(db,'confirm',another['id'])
    sender=AsyncMock()
    worker=BroadcastWorker(db.sessions,sender)
    await drain(worker)
    sender.assert_awaited_once_with(10002,TEXT)
    with pytest.raises(BroadcastBusy):
        await call(db,'confirm',another['id'])
    # Newly created accounts are never added automatically.


async def test_stale_preview_and_revoke_after_confirm(db):
    a,b=await setup(db)
    draft=await call(db,'preview',TEXT,[a.id,b.id])
    await db.call('change_user',10001,10002,active=False,private=True)
    with pytest.raises(BroadcastChanged):
        await call(db,'confirm',draft['id'])
    next_draft=await call(db,'preview',TEXT,[b.id])
    await call(db,'confirm',next_draft['id'])
    await db.call('change_user',10001,10003,active=False,private=True)
    sender=AsyncMock()
    await drain(BroadcastWorker(db.sessions,sender))
    sender.assert_not_called()
    status=await call(db,'status',next_draft['id'])
    assert status['status']=='finished' and status['skipped']==1


async def test_admin_access_changed_and_expiry_prevent_sends(db):
    a,b=await setup(db)
    other,_=await active(db,10004,Role.ADMIN)
    draft=await call(db,'preview',TEXT,[a.id,b.id])
    await call(db,'confirm',draft['id'])
    await db.call('change_user',10004,10001,role=Role.MANAGER,private=True)
    sender=AsyncMock()
    await drain(BroadcastWorker(db.sessions,sender))
    sender.assert_not_called()
    async with db.sessions() as s:
        job=await s.get(Broadcast,draft['id'])
        assert job.status=='finished' and job.body is None
        assert {r.status for r in await s.scalars(select(Recipient).where(Recipient.broadcast_id==job.id))}=={'skipped'}
    with pytest.raises(AccessDenied):
        await call(db,'status',draft['id'],actor=10004)


async def test_expired_preview_and_delivery_no_send(db):
    a,b=await setup(db)
    draft=await call(db,'preview',TEXT,[a.id])
    async with db.sessions.begin() as s:
        await s.execute(update(Broadcast).where(Broadcast.id==draft['id']).values(expires_at=func.now()-timedelta(seconds=1)))
    with pytest.raises(BroadcastChanged):
        await call(db,'confirm',draft['id'])
    worker=BroadcastWorker(db.sessions,AsyncMock())
    await drain(worker)
    assert (await call(db,'status',draft['id']))['status']=='expired'
    draft=await call(db,'preview',TEXT,[b.id])
    await call(db,'confirm',draft['id'])
    async with db.sessions.begin() as s:
        await s.execute(update(Broadcast).where(Broadcast.id==draft['id']).values(expires_at=func.now()-timedelta(seconds=1)))
    await drain(worker)
    worker.sender.assert_not_called()
    status=await call(db,'status',draft['id'])
    assert status['status']=='finished' and status['skipped']==1


async def test_terminal_failures_and_uncertain_crash_no_retry(db):
    a,b=await setup(db)
    recipients=await call(db,'recipients')
    draft=await call(db,'preview',TEXT,[r['id'] for r in recipients])
    await call(db,'confirm',draft['id'])
    async with db.sessions.begin() as s:
        await s.execute(update(Recipient).where(Recipient.broadcast_id==draft['id'],Recipient.user_id==a.id)
                        .values(status='attempting',attempted_at=func.now()-timedelta(seconds=60)))
    sender=AsyncMock(side_effect=[
        TelegramForbiddenError(method=SendMessage(chat_id=10001,text='synthetic'),message='blocked'),
        TelegramNetworkError(method=SendMessage(chat_id=10003,text='synthetic'),message='uncertain'),
    ])
    await drain(BroadcastWorker(db.sessions,sender))
    assert {c.args[0] for c in sender.await_args_list}=={10001,10003}
    assert sender.await_count==2
    status=await call(db,'status',draft['id'])
    assert status['error']==1 and status['uncertain']==2 and status['status']=='finished'
    assert not await BroadcastWorker(db.sessions,sender).run_one()
    assert sender.await_count==2


async def test_scheduler_uses_plain_private_message_only(db):
    a,_=await setup(db)
    draft=await call(db,'preview','<b>обычный текст</b>',[a.id])
    await call(db,'confirm',draft['id'])
    bot=AsyncMock()
    scheduler=NotificationScheduler(db.sessions,bot)
    await scheduler.broadcast_tick()
    assert bot.send_message.await_count==1
    args=bot.send_message.await_args
    assert args.args==(10002,'<b>обычный текст</b>') and args.kwargs['parse_mode'] is None
    assert args.kwargs['link_preview_options'].is_disabled


async def test_concurrent_confirmation_and_same_name_choices(db):
    a,b=await setup(db)
    # Same names still get distinct internal account labels, not Telegram IDs.
    async with db.sessions.begin() as s:
        for actor in (a,b):
            from app.models import Employee
            person=await s.get(Employee,actor.employee_id)
            person.first_name,person.last_name='Одинаковое','Имя'
    labels=await call(db,'recipients')
    names={r['id']:r['name'] for r in labels}
    assert names[a.id]!=names[b.id] and '10002' not in names[a.id]
    draft=await call(db,'preview',TEXT,[a.id])
    assert draft['recipients']==[{'id':a.id,'name':names[a.id]}]
    results=await asyncio.gather(call(db,'confirm',draft['id']),call(db,'confirm',draft['id']))
    assert all(r['status']=='queued' and r['count']==1 for r in results)
    sender=AsyncMock()
    await drain(BroadcastWorker(db.sessions,sender))
    sender.assert_awaited_once_with(10002,TEXT)
