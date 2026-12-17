"""E2E runner only: isolated synthetic schema, real signed authorization, no bot API."""
import asyncio
import os
import uuid
from datetime import timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.engine import make_url
import uvicorn

from app.api.main import create_app
from app.config import Settings
from app.db import create_database
from app.models import Role
from app.repositories.access import AccessRepository
from app.services.access import AccessService
from app.services.employees import EmployeeService
from app.services.wishlists import WishlistService
from app.services.calendar import CalendarService
from app.services.reminders import ReminderService


async def main():
    url = os.environ.get('TEST_DATABASE_URL', '')
    parsed = make_url(url)
    if os.environ.get('MINIAPP_E2E') != '1' or not parsed.database or not (parsed.database.startswith('test_') or parsed.database.endswith('_test')):
        raise RuntimeError('E2E requires an explicit isolated test database')
    schema = 'miniapp_e2e_' + uuid.uuid4().hex
    admin, _ = create_database(url)
    async with admin.begin() as conn:
        await conn.execute(text(f'CREATE SCHEMA {schema}'))
    args = {'server_settings': {'search_path':schema}}
    engine, sessions = create_database(url, connect_args=args)
    try:
        config = Config('alembic.ini')
        config.attributes.update(database_url=url, connect_args=args)
        await asyncio.to_thread(command.upgrade,config,'head')
        async with sessions.begin() as session:
            repo=AccessRepository(session)
            await repo.bootstrap([10001])
            access=AccessService(repo)
            for actor,role in [(10002,Role.EMPLOYEE),(10003,Role.EMPLOYEE),(10004,Role.MANAGER),(10005,Role.EMPLOYEE),(10006,Role.EMPLOYEE)]:
                _,token=await access.create_invitation(10001,role,private=True)
                await access.redeem(actor,token,private=True)
            today=(await repo.now()).astimezone(ZoneInfo('Europe/Minsk')).date()
            employee=await EmployeeService(session).create(10001,{'first_name':'Анна','last_name':'Примерова','birth_day':15,'birth_month':6,'telegram_id':10003},private=True)
            await WishlistService(session).create(10003,{'title':'Наушники или сертификат в книжный','estimated_cost':'150'},private=True)
            await EmployeeService(session).create(10001,{'first_name':'Алексей','last_name':'Модельный','birth_day':today.day,'birth_month':today.month,'telegram_id':10001},private=True)
            await EmployeeService(session).create(10001,{'first_name':'Ирина','last_name':'Образцова','birth_day':22,'birth_month':9,'telegram_id':10004},private=True)
            await EmployeeService(session).create(10001,{'first_name':'Тестовая','last_name':'Пустая','birth_day':1,'birth_month':1,'telegram_id':10006},private=True)
            await ReminderService(session).started(10001,private=True)
            await ReminderService(session).started(10004,private=True)
            await ReminderService(session).assign(10001,10004,True,private=True)
            await CalendarService(session).save(10001,{'title':'Встреча команды','starts_on':today+timedelta(days=2),'location':'Офис','days':[1,0]},private=True)
            from app.services.notifications import NotificationPlanner
            await NotificationPlanner(session).plan()
        from app.excel import HEADERS, workbook_bytes
        Path('artifacts').mkdir(exist_ok=True)
        Path('artifacts/e2e-import.xlsx').write_bytes(workbook_bytes(HEADERS,[['Тестовая','Табличная',None,15,6]]))
        settings=Settings(_env_file=None,bot_token='123456:synthetic_test_token',postgres_password='synthetic',miniapp_enabled=True,miniapp_url=os.environ.get('MINIAPP_TEST_ORIGIN','http://127.0.0.1:18792'),miniapp_bot_username='synthetic_test_bot')
        server=uvicorn.Server(uvicorn.Config(create_app(settings,sessions),host='127.0.0.1',port=int(os.environ.get('MINIAPP_TEST_PORT','18793')),access_log=False,log_level='warning'))
        await server.serve()
    finally:
        await engine.dispose()
        async with admin.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA {schema} CASCADE'))
        await admin.dispose()


if __name__ == '__main__':
    asyncio.run(main())
