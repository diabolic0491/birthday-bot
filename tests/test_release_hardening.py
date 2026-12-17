"""Regression probes for deployment, delivery and concurrent workbook handling."""
import asyncio
import os
from datetime import timedelta
from unittest.mock import AsyncMock
from uuid import uuid4

import asyncpg
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import select, text
from sqlalchemy.engine import make_url

from app.db_roles import BACKUP, MIGRATE, OWNER, RUNTIME, provision
from app.models import ApiSession, AuditLog, FileDelivery
from app.repositories.access import AccessRepository
from app.services.file_delivery import FileDeliveryService, FileDeliveryWorker
from app.services.reminders import ReminderService


async def test_existing_database_transition_and_runtime_history_acl(db, monkeypatch):
    url = make_url(os.environ['TEST_DATABASE_URL'])
    identifier = 'test_roles_' + uuid4().hex[:16]
    admin = await asyncpg.connect(url.set(drivername='postgresql').render_as_string(hide_password=False))
    await admin.execute(f'CREATE DATABASE "{identifier}" TEMPLATE template0')
    source = url.set(database=identifier)
    password = {r: f'synthetic-{r}-credentials-hardening' for r in (MIGRATE, RUNTIME, BACKUP)}
    target = owner = runtime = backup = None
    try:
        config = Config('alembic.ini')
        config.attributes['database_url'] = source
        await asyncio.to_thread(command.upgrade, config, '0011_staff_indexes')
        target = await asyncpg.connect(source.set(drivername='postgresql').render_as_string(hide_password=False))
        await target.execute("INSERT INTO employees(first_name,last_name,birth_day,birth_month) VALUES ('Тест','Пример',1,1)")
        await provision(target, password)
        await provision(target, password)
        migrator = source.set(username=MIGRATE, password=password[MIGRATE])
        config.attributes['database_url'] = migrator
        with monkeypatch.context() as patch:
            patch.setenv('BIRTHDAI_MANAGED_ROLES', '1')
            await asyncio.to_thread(command.upgrade, config, 'head')
            await asyncio.to_thread(command.upgrade, config, 'head')
            await asyncio.to_thread(command.check, config)

        async def connect(role):
            return await asyncpg.connect(source.set(drivername='postgresql', username=role,
                password=password[role]).render_as_string(hide_password=False))
        runtime = await connect(RUNTIME)
        backup = await connect(BACKUP)
        assert await runtime.fetchval('SELECT current_user') == RUNTIME
        assert await runtime.fetchval('SELECT count(*) FROM employees') == 1
        await runtime.execute("UPDATE employees SET first_name='Проверка'")
        await runtime.execute("INSERT INTO audit_logs(entity,entity_id,action,details) VALUES ('employee','1','updated','{}')")
        for sql in ('UPDATE audit_logs SET details=details', 'DELETE FROM audit_logs', 'TRUNCATE audit_logs',
                    'ALTER TABLE audit_logs DISABLE TRIGGER USER', 'CREATE TABLE denied(id int)',
                    'SET ROLE birthdai_owner', 'DROP TABLE audit_logs', 'UPDATE alembic_version SET version_num=version_num'):
            with pytest.raises(asyncpg.InsufficientPrivilegeError):
                await runtime.execute(sql)
        assert await backup.fetchval('SELECT count(*) FROM audit_logs') == 1
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await backup.execute('DELETE FROM employees')
        owner = await connect(MIGRATE)
        await owner.execute(f'SET ROLE {OWNER}')
        with pytest.raises(asyncpg.RaiseError, match='append only'):
            await owner.execute('TRUNCATE audit_logs')
        assert await target.fetchval('SELECT count(*) FROM audit_logs') == 1
    finally:
        for connection in (target, owner, runtime, backup):
            if connection is not None:
                await connection.close()
        await admin.execute(f'DROP DATABASE "{identifier}"')
        await admin.close()


@pytest.mark.parametrize('state,terminal', [('pending', 'expired'), ('sending', 'uncertain')])
async def test_terminal_delivery_survives_session_and_intent_gc(db, state, terminal):
    async with db.sessions.begin() as s:
        repo = AccessRepository(s)
        await ReminderService(s).started(10001, private=True)
        actor, now = await repo.user(10001), await repo.now()
        login = ApiSession(digest='f' * 64, user_id=actor.id, access_epoch=actor.access_epoch,
                           expires_at=now+timedelta(minutes=1))
        s.add(login)
        await s.flush()
        identifier = await FileDeliveryService(s).queue(10001, login, {'kind': 'template'})
        job = await s.get(FileDelivery, identifier)
        job.status = state
        job.expires_at = now - timedelta(days=2)
        await s.delete(login)
    sender = AsyncMock()
    worker = FileDeliveryWorker(db.sessions, sender)
    assert await worker.run_one()
    assert not await worker.run_one()
    sender.assert_not_called()
    async with db.sessions() as s:
        assert await s.get(FileDelivery, identifier) is None
        rows = list(await s.scalars(select(AuditLog).where(AuditLog.entity == 'file_delivery',
            AuditLog.entity_id == str(identifier)).order_by(AuditLog.id)))
        assert [r.action for r in rows] == ['queued', terminal]
        assert rows[0].correlation_id == rows[1].correlation_id
        assert rows[1].details['reason'] in {'access_or_expiry', 'delivery_uncertain'}


async def test_excel_decoder_does_not_hold_the_access_lock(db, monkeypatch):
    from app.services import excel
    from app.excel import HEADERS, workbook_bytes
    import threading

    start, resume = threading.Event(), threading.Event()
    real = excel.read_employees
    def pause(*args, **kwargs):
        start.set()
        if not resume.wait(10):
            raise TimeoutError
        return real(*args, **kwargs)
    monkeypatch.setattr(excel, 'read_employees', pause)
    content = workbook_bytes(HEADERS, [['Тест', 'Конкурентный', None, 1, 1]])
    async def preview():
        async with db.sessions.begin() as s:
            return await excel.ExcelService(s).preview_review(10001, content, private=True)
    async def concurrent_write():
        async with db.sessions.begin() as s:
            await AccessRepository(s).lock_changes()
            await s.execute(text('SELECT 1'))
    task = asyncio.create_task(preview())
    try:
        assert await asyncio.to_thread(start.wait, 5)
        await asyncio.wait_for(concurrent_write(), timeout=2)
    finally:
        resume.set()
        result = await task
    assert result['valid'] == 1


@pytest.mark.parametrize('headers,expected', [
    ([(b'x-forwarded-for', b'192.0.2.1')], '172.20.0.3'),
    ([(b'x-birthdai-client-ip', b'192.0.2.1')], '172.20.0.3'),
    ([(b'x-birthdai-proxy-key', b'a'*64), (b'x-birthdai-client-ip', b'::ffff:192.0.2.1')], '192.0.2.1'),
    ([(b'x-birthdai-proxy-key', b'a'*64), (b'x-birthdai-client-ip', b'192.0.2.1, 192.0.2.2')], '172.20.0.3'),
])
def test_proxy_only_accepts_authenticated_single_normalized_address(headers, expected):
    from starlette.requests import Request
    from app.api.proxy import client_ip
    request = Request({'type':'http', 'client':('172.20.0.3', 80), 'headers':headers})
    assert client_ip(request, 'a'*64) == expected


async def test_staff_requests_continue_during_real_api_preview(db, monkeypatch):
    from time import perf_counter
    from statistics import quantiles
    import threading
    from app.api import dependencies
    from app.api.main import create_app
    from app.config import Settings
    from app.excel import HEADERS, workbook_bytes
    from tests.test_api import TOKEN, client, key

    settings = Settings(_env_file=None, bot_token=TOKEN, postgres_password='synthetic',
                        miniapp_enabled=True, miniapp_url='https://example.invalid')
    api = create_app(settings, db.sessions)
    start, resume = threading.Event(), threading.Event()
    real = dependencies.read_employees
    def pause(*args, **kwargs):
        start.set()
        if not resume.wait(12):
            raise TimeoutError
        return real(*args, **kwargs)
    monkeypatch.setattr(dependencies, 'read_employees', pause)
    content = workbook_bytes(HEADERS, [['Тест', 'Нагрузка', None, 1, 1]])
    async with client(api) as cli:
        upload = asyncio.create_task(cli.post('/api/v1/staff/excel/import/preview',
            files={'file': ('synthetic.xlsx', content)}, headers=key()))
        async def profile_read():
            started = perf_counter()
            result = await cli.get('/api/v1/staff/overview')
            assert result.status_code == 200
            return (perf_counter() - started) * 1000
        try:
            assert await asyncio.to_thread(start.wait, 6)
            measurements = await asyncio.wait_for(asyncio.gather(*(profile_read() for _ in range(20))), 5)
            assert not upload.done()
            print(f'Concurrent staff reads under suspended XLSX parser: 20/20, p95 {quantiles(measurements, n=20, method="inclusive")[-1]:.1f} ms')
        finally:
            resume.set()
            result = await upload
        assert result.status_code == 200 and result.json()['valid'] == 1
