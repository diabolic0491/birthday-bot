from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine


def create_database(url, *, audit_source="unknown", **kwargs):
    engine = create_async_engine(url, pool_pre_ping=True, hide_parameters=True, **kwargs)
    return engine, async_sessionmaker(engine, expire_on_commit=False, info={"audit_source":audit_source})

SCHEMA_REVISION = '0012_manual_broadcasts'
