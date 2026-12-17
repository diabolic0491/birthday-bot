import asyncio
from io import StringIO

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from app.models import Employee


def test_offline_migration():
    output = StringIO()
    config = Config('alembic.ini', output_buffer=output)
    config.attributes['database_url'] = 'postgresql+asyncpg://test:test@localhost/birthday_test'
    command.upgrade(config, 'head', sql=True)
    sql = output.getvalue()
    assert 'CREATE TABLE employees' in sql
    assert 'CREATE TABLE users' in sql
    assert 'CREATE TABLE invitations' in sql
    assert 'UNIQUE (token_digest)' in sql


async def test_migration_roundtrip_and_metadata(db):
    # Verifies actual PostgreSQL DDL and that model changes have a migration.
    await asyncio.to_thread(command.check, db.config)
    await asyncio.to_thread(command.upgrade, db.config, 'head')
    await asyncio.to_thread(command.downgrade, db.config, 'base')
    async with db.engine.connect() as connection:
        tables = await connection.run_sync(lambda conn: inspect(conn).get_table_names())
        assert set(tables) == {'alembic_version'}
    await asyncio.to_thread(command.upgrade, db.config, 'head')
    await asyncio.to_thread(command.check, db.config)
    async with db.engine.connect() as connection:
        assert await connection.scalar(text('SELECT version_num FROM alembic_version')) == '0012_release_hardening'


async def test_employee_upgrade_keeps_existing_cards(db):
    await asyncio.to_thread(command.downgrade, db.config, '0001_access')
    async with db.engine.begin() as connection:
        await connection.execute(text(
            "INSERT INTO employees (first_name, last_name, birth_day, birth_month) "
            "VALUES ('Тест', 'Примеров', 29, 2)"
        ))
    await asyncio.to_thread(command.upgrade, db.config, 'head')
    async with db.engine.connect() as connection:
        row = (await connection.execute(text('SELECT version, birth_day, birth_year FROM employees'))).one()
        assert tuple(row) == (1, 29, None)
        settings = (await connection.execute(text('SELECT timezone, send_hour, send_minute, leap_policy FROM reminder_settings'))).one()
        assert tuple(settings) == ('Europe/Minsk', 9, 0, 'feb28')
        user = (await connection.execute(text('SELECT role, started_at FROM users WHERE telegram_id = 10001'))).one()
        assert tuple(user) == ('admin', None)
        assert await connection.scalar(text('SELECT count(*) FROM recipient_chats')) == 0


async def test_wishlist_migration_preserves_money_and_audit(db):
    from tests.test_collections import setup
    from app.models import AuditLog
    from sqlalchemy import func, select
    identifier, _, _, participant = await setup(db)
    await db.historical_collections('record', 10001, identifier, participant.id, '12.30', 'payment', 'preserved', private=True)
    async with db.sessions() as session:
        before = await session.scalar(select(func.count()).select_from(AuditLog))
    await asyncio.to_thread(command.downgrade, db.config, '0004_collections')
    await asyncio.to_thread(command.upgrade, db.config, 'head')
    assert str((await db.historical_collections('report', 10001, identifier, private=True))['total']) == '12.30'
    async with db.sessions() as session:
        assert await session.scalar(select(func.count()).select_from(AuditLog)) == before


@pytest.mark.parametrize('day,month,year', [(31, 4, None), (30, 2, None), (1, 13, None),
                                         (29, 2, 2025), (1, 1, 0)])
async def test_invalid_birth_dates_rejected_by_database(db, day, month, year):
    with pytest.raises(IntegrityError):
        async with db.sessions.begin() as session:
            session.add(Employee(first_name='Тест', last_name='Примеров',
                                 birth_day=day, birth_month=month, birth_year=year))


async def test_unique_employee_link_and_telegram_id(db):
    from app.models import Role, User
    with pytest.raises(IntegrityError):
        async with db.sessions.begin() as session:
            session.add(User(telegram_id=10001, role=Role.EMPLOYEE))
    async with db.sessions.begin() as session:
        employee = Employee(first_name='Тест', last_name='Примеров', birth_day=29, birth_month=2)
        session.add(employee)
        await session.flush()
        employee_id = employee.id
        session.add(User(telegram_id=10002, role=Role.EMPLOYEE, employee_id=employee_id))
    with pytest.raises(IntegrityError):
        async with db.sessions.begin() as session:
            session.add(User(telegram_id=10003, role=Role.EMPLOYEE, employee_id=employee_id))


async def test_ux_v2_upgrade_suppresses_legacy_recipients_and_keeps_sent_money(db):
    from tests.test_collections import setup
    from app.models import ContributionTransaction
    from sqlalchemy import select
    identifier, _, _, participant = await setup(db)
    await db.historical_collections('record', 10001, identifier, participant.id, '12.30', 'payment', 'before-v2', private=True)
    async with db.sessions() as session:
        history = [(r.id, r.amount, r.kind) for r in await session.scalars(select(ContributionTransaction))]
    await asyncio.to_thread(command.downgrade, db.config, '0007_excel')
    async with db.engine.begin() as conn:
        await conn.execute(text('UPDATE users SET started_at = now()'))
        await conn.execute(text("""INSERT INTO recipient_chats (chat_id, kind, user_id, approved_by_id)
            SELECT telegram_id, 'private', id, (SELECT id FROM users WHERE telegram_id = 10001) FROM users"""))
        await conn.execute(text("""INSERT INTO recipient_chats (chat_id, kind, approved_by_id)
            VALUES (-10001, 'group', (SELECT id FROM users WHERE telegram_id = 10001))"""))
        await conn.execute(text("""INSERT INTO notification_logs
            (event_key, occurrence, recipient_id, scheduled_day, kind, reasons, due_at, expires_at, next_attempt_at, status)
            SELECT 'legacy:' || r.id || ':' || s.status, current_date, r.id, current_date, 'collection', '[]',
                now(), now() + interval '1 day', now(), s.status FROM recipient_chats r
                CROSS JOIN (VALUES ('pending'), ('retry'), ('sending'), ('sent')) s(status)"""))
    await asyncio.to_thread(command.upgrade, db.config, 'head')
    await asyncio.to_thread(command.upgrade, db.config, 'head')
    async with db.engine.connect() as conn:
        assert await conn.scalar(text('SELECT count(*) FROM recipient_chats WHERE authorized')) == 1
        assert await conn.scalar(text("SELECT count(*) FROM notification_logs WHERE status IN ('pending', 'retry', 'sending')")) == 0
        assert await conn.scalar(text("SELECT count(*) FROM notification_logs WHERE status = 'sent'")) == 4
        assert await conn.scalar(text("SELECT count(*) FROM notification_logs WHERE uncertain")) == 4
    async with db.sessions() as session:
        assert [(r.id, r.amount, r.kind) for r in await session.scalars(select(ContributionTransaction))] == history
    assert str((await db.historical_collections('report', 10001, identifier, private=True))['total']) == '12.30'
