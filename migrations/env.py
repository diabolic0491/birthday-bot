import asyncio
import os

from alembic import context
from sqlalchemy import inspect, pool
from sqlalchemy.ext.asyncio import create_async_engine

from app.models import Base


def database_url():
    # Programmatic/isolated test configuration must not load production .env.
    supplied = context.config.attributes.get('database_url')
    if supplied is not None:
        return supplied
    if os.environ.get('TEST_DATABASE_URL'):
        return os.environ['TEST_DATABASE_URL']
    from app.config import DatabaseSettings
    return DatabaseSettings().database_url


def migrate(connection):
    context.configure(connection=connection, target_metadata=Base.metadata,
                      compare_type=True)
    with context.begin_transaction():
        context.run_migrations()
        if os.environ.get('BIRTHDAI_MANAGED_ROLES') == '1':
            from app.db_roles import OWNER, TABLES, runtime_acl
            if connection.exec_driver_sql('SELECT current_user').scalar_one() != OWNER:
                raise RuntimeError('Alembic must use the dedicated migration login and owner role')
            tables = set(inspect(connection).get_table_names(schema='public'))
            if tables - TABLES:
                raise RuntimeError('Unexpected public tables')
            runtime_acl(connection.exec_driver_sql, tables)


async def online():
    args = dict(context.config.attributes.get('connect_args', {}))
    if os.environ.get('BIRTHDAI_MANAGED_ROLES') == '1':
        from app.db_roles import OWNER
        args['server_settings'] = {'role': OWNER, 'search_path': 'public'}
    engine = create_async_engine(
        database_url(), poolclass=pool.NullPool, hide_parameters=True,
        connect_args=args,
    )
    try:
        async with engine.connect() as connection:
            await connection.run_sync(migrate)
    finally:
        await engine.dispose()


if context.is_offline_mode():
    context.configure(url=database_url(), target_metadata=Base.metadata,
                      literal_binds=True, dialect_opts={'paramstyle': 'named'})
    with context.begin_transaction():
        context.run_migrations()
else:
    asyncio.run(online())
