from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine


def create_database(url, **kwargs):
    engine = create_async_engine(url, pool_pre_ping=True, hide_parameters=True, **kwargs)
    return engine, async_sessionmaker(engine, expire_on_commit=False)

SCHEMA_REVISION = '0009_miniapp'
