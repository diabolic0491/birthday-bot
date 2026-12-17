"""Full PostgreSQL 16 recovery drill using synthetic data and a fake sender."""
import asyncio
from datetime import timedelta
import os
import uuid
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select, update
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError

from app.db import create_database
from app.excel import HEADERS, workbook_bytes
from app.models import Base, ContributionTransaction, NotificationLog, Role
from app.repositories.access import AccessRepository
from app.repositories.notifications import NotificationRepository
from app.services.access import AccessDenied, AccessService, InvalidInvitation
from app.services.calendar import CalendarService
from app.services.collections import _HistoricalCollectionService as CollectionService
from app.services.excel import ExcelService
from app.services.notifications import NotificationPlanner, NotificationWorker
from app.services.wishlists import WishlistService
from scripts.backup import BackupError, DatabaseTools, backup, restore
from tests.test_access import invite, register
from tests.test_collections import setup
from tests.test_notifications import Sender


async def table_snapshot(sessions):
    async with sessions() as session:
        return {name: [dict(row) for row in (await session.execute(
            select(table).order_by(*table.primary_key.columns))).mappings()]
                for name, table in Base.metadata.tables.items()}


async def test_real_backup_restore_preserves_business_state_and_queue(db, tmp_path):
    container = os.environ.get('BACKUP_TEST_CONTAINER')
    if not container:
        pytest.skip('Set BACKUP_TEST_CONTAINER for the PostgreSQL 16 backup/restore drill')
    tools = DatabaseTools(container=container)
    parsed = make_url(os.environ['TEST_DATABASE_URL'])
    assert await asyncio.to_thread(tools.source_name) == parsed.database
    identifier, _, _, participant = await setup(db)
    await db.historical_collections('record', 10001, identifier, participant.id, '7.50', 'payment',
                         'recovery-payment', private=True)
    await db.wishlists('create', 10002, {'title': 'Синтетическое пожелание'}, private=True)
    await register(db, 10004, Role.MANAGER)
    await db.call('change_user', 10001, 10004, active=False, private=True)
    _, invitation_token = await invite(db)
    recipient = await db.reminders('started', 10001, private=True)
    async with db.sessions.begin() as session:
        now = await AccessRepository(session).now()
        day = now.astimezone(ZoneInfo('Europe/Minsk')).date()
        event_id = await CalendarService(session).save(
            10001, {'title': 'Синтетическая встреча', 'starts_on': day + timedelta(days=1), 'days': [1]},
            private=True)
        _, _, errors, import_token = await ExcelService(session).preview(
            10001, workbook_bytes(HEADERS, [['Тест', 'Восстановленный', None, 2, 3]]), private=True)
        assert not errors
        await NotificationPlanner(session).plan(now)
        pending = NotificationLog(event_key=f'collection:{identifier}', collection_id=identifier,
            occurrence=day, recipient_id=recipient.id, scheduled_day=day, kind='collection', reasons=['opening'],
            due_at=now, expires_at=now + timedelta(days=1), next_attempt_at=now)
        session.add(pending)
        await session.flush()
        pending.status, pending.attempts = 'sending', 1
        pending.claim_token, pending.lease_until = 'synthetic_claim', now - timedelta(seconds=1)
        pending_id = pending.id
        sent = await session.scalar(select(NotificationLog).where(NotificationLog.event_id == event_id))
        assert sent is not None
        sent.status, sent.sent_at, sent.telegram_message_id = 'sent', now, 77
        sent_id = sent.id
    snapshot = await table_snapshot(db.sessions)
    folder = tmp_path / 'recovery-copy'
    await asyncio.to_thread(backup, tools, folder)
    target = 'birthday_restore_test_' + uuid.uuid4().hex[:16]
    engine = None
    created = False
    try:
        await asyncio.to_thread(restore, tools, folder, target)
        created = True
        engine, sessions = create_database(parsed.set(database=target),
                                          connect_args=db.config.attributes['connect_args'])
        assert await table_snapshot(sessions) == snapshot
        with pytest.raises(BackupError):
            await asyncio.to_thread(restore, tools, folder, target)
        async with sessions.begin() as session:
            access = AccessService(AccessRepository(session))
            await AccessRepository(session).bootstrap([10004])
            with pytest.raises(AccessDenied):
                await access.require(10004, private=True)
            with pytest.raises(AccessDenied):
                await CollectionService(session).report(10002, identifier, private=True)
            report = await CollectionService(session).report(10003, identifier, private=True)
            assert str(report['own']['paid']) == '7.50'
            assert (await WishlistService(session).list(10002, private=True))['items'][0]['title'] == 'Синтетическое пожелание'
            assert await CalendarService(session).inspect(10001, event_id, private=True)
            assert await ExcelService(session).confirm(10001, import_token, private=True) == 1
            await access.redeem(10005, invitation_token, private=True)
        async with sessions.begin() as session:
            with pytest.raises(InvalidInvitation):
                await AccessService(AccessRepository(session)).redeem(10006, invitation_token, private=True)
        with pytest.raises(DBAPIError):
            async with sessions.begin() as session:
                await session.execute(update(ContributionTransaction).values(amount=99))
        async with sessions.begin() as session:
            assert (await session.get(NotificationLog, sent_id)).status == 'sent'
            claim = await NotificationRepository(session).claim(now + timedelta(minutes=1))
            assert claim is None
            row = await session.get(NotificationLog, pending_id)
            assert row.status == 'skipped' and row.uncertain and row.attempts == 1 and row.claim_token is None
            from app.services.collections import CollectionService as RuntimeCollections
            with pytest.raises(AccessDenied):
                await RuntimeCollections(session).report(10001, identifier, private=True)
        sender = Sender()
        worker = NotificationWorker(sessions, sender)
        future = now + timedelta(days=2)
        while await worker.run_one(future):
            pass
        assert sender.calls == []
        async with sessions() as session:
            assert (await session.get(NotificationLog, sent_id)).status == 'sent'
    finally:
        if engine is not None:
            await engine.dispose()
        if created:
            # Remove only the unique scratch database created by this synthetic test.
            await asyncio.to_thread(tools.run,
                                    'exec dropdb --username="$POSTGRES_USER" --maintenance-db=template1 -- "$1"', target)


async def test_restore_keeps_unicode_locale_across_database_templates(db, tmp_path):
    """Use a real custom dump on a Unicode DB distinct from the cluster template."""
    import json
    from scripts.backup import LOCALE_SQL

    container = os.environ.get('BACKUP_TEST_CONTAINER')
    if not container:
        pytest.skip('Requires the PostgreSQL 16 recovery container')
    suffix = uuid.uuid4().hex[:12]
    source, target = 'test_unicode_' + suffix, 'birthday_restore_unicode_' + suffix
    tools = DatabaseTools(container=container)

    class SourceTools(DatabaseTools):
        def run(self, command, *args, **kwargs):
            return super().run('export POSTGRES_DB="$1"; shift; ' + command, source, *args, **kwargs)

    scoped = SourceTools(container=container)
    # template0 disallows direct connections; read its metadata from an operator connection.
    template = json.loads(tools.run(
        'exec psql -X -At -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "$1"',
        LOCALE_SQL.replace('datname=current_database()', "datname='template0'")))
    source_options = ('--locale-provider=icu', '--icu-locale=und', '--locale=C.UTF-8') if (
        template['provider'] == 'c' and template['ctype'] == 'C.UTF-8'
    ) else ('--locale-provider=libc', '--locale=C.UTF-8')
    tools.run('name="$1"; shift; exec createdb --username="$POSTGRES_USER" --template=template0 '
              '--encoding=UTF8 "$@" -- "$name"', source, *source_options)
    try:
        scoped.run('exec psql -X -At -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "$1"',
                   "CREATE TABLE names(name text); INSERT INTO names VALUES ('Тест');")
        folder = tmp_path / 'unicode'
        await asyncio.to_thread(backup, scoped, folder)
        assert scoped.locale() != template
        await asyncio.to_thread(restore, scoped, folder, target)
        assert scoped.locale(target) == scoped.locale()
        result = scoped.run('exec psql -X -At -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$1" -c "$2"',
                            target, "SELECT count(*) FROM names WHERE name ILIKE '%тест%'")
        assert result.strip() == b'1'
    finally:
        for name in (source, target):
            tools.run('exec dropdb --if-exists --username="$POSTGRES_USER" --maintenance-db=template1 -- "$1"', name)
