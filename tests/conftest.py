import asyncio
import os
import uuid
from dataclasses import dataclass

import pytest
import pytest_asyncio
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.engine import make_url

from app.db import create_database
from app.repositories.access import AccessRepository
from app.services.access import AccessService
from app.services.employees import EmployeeService
from app.services.reminders import ReminderService
from app.services.collections import CollectionService, _HistoricalCollectionService
from app.services.wishlists import WishlistService


@dataclass
class Database:
    engine: object
    sessions: object
    config: Config

    async def call(self, method, *args, **kwargs):
        async with self.sessions.begin() as session:
            service = AccessService(AccessRepository(session))
            return await getattr(service, method)(*args, **kwargs)

    async def employees(self, method, *args, **kwargs):
        async with self.sessions.begin() as session:
            return await getattr(EmployeeService(session), method)(*args, **kwargs)

    async def reminders(self, method, *args, **kwargs):
        async with self.sessions.begin() as session:
            return await getattr(ReminderService(session), method)(*args, **kwargs)

    async def collections(self, method, *args, **kwargs):
        async with self.sessions.begin() as session:
            return await getattr(CollectionService(session), method)(*args, **kwargs)

    async def historical_collections(self, method, *args, **kwargs):
        async with self.sessions.begin() as session:
            return await getattr(_HistoricalCollectionService(session), method)(*args, **kwargs)

    async def wishlists(self, method, *args, **kwargs):
        async with self.sessions.begin() as session:
            return await getattr(WishlistService(session), method)(*args, **kwargs)


@pytest_asyncio.fixture
async def db():
    url = os.environ.get('TEST_DATABASE_URL')
    if not url:
        pytest.skip('Set TEST_DATABASE_URL to a separate PostgreSQL test database')
    parsed = make_url(url)
    if parsed.drivername != 'postgresql+asyncpg' or not parsed.database or not (
        parsed.database.startswith('test_') or parsed.database.endswith('_test')
    ):
        pytest.fail('TEST_DATABASE_URL must use asyncpg and a database named test_* or *_test')
    schema = 'test_' + uuid.uuid4().hex
    admin_engine, _ = create_database(url)
    async with admin_engine.begin() as connection:
        await connection.execute(text(f'CREATE SCHEMA {schema}'))
    connect_args = {'server_settings': {'search_path': schema}}
    config = Config('alembic.ini')
    config.attributes.update(database_url=url, connect_args=connect_args)
    engine, sessions = create_database(url, connect_args=connect_args)
    try:
        await asyncio.to_thread(command.upgrade, config, 'head')
        async with sessions.begin() as session:
            await AccessRepository(session).bootstrap([10001])
        yield Database(engine, sessions, config)
    finally:
        await engine.dispose()
        async with admin_engine.begin() as connection:
            await connection.execute(text(f'DROP SCHEMA {schema} CASCADE'))
        await admin_engine.dispose()
