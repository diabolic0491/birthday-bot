"""Reproducible P1 synthetic profile, isolated schema; never accepts a production DB."""
import asyncio
import json
import os
from pathlib import Path
from statistics import median
from time import perf_counter
from uuid import uuid4
from alembic import command
from alembic.config import Config
from sqlalchemy import event, text
from sqlalchemy.engine import make_url
from app.db import create_database
from app.repositories.access import AccessRepository
from app.services.miniapp import MiniAppService


async def main():
    url = os.environ['TEST_DATABASE_URL']
    parsed = make_url(url)
    if parsed.drivername != 'postgresql+asyncpg' or not parsed.database or not (
            parsed.database.startswith('test_') or parsed.database.endswith('_test')):
        raise ValueError('Separate synthetic test database required')
    schema = 'test_profile_' + uuid4().hex
    admin, _ = create_database(url)
    async with admin.begin() as conn:
        await conn.execute(text(f'CREATE SCHEMA {schema}'))
    args = {'server_settings': {'search_path': schema}}
    engine, sessions = create_database(url, connect_args=args)
    cfg = Config('alembic.ini')
    cfg.attributes.update(database_url=url, connect_args=args)
    results = {'rows': 20000, 'repeats': 12, 'schema': 'isolated synthetic, PG16'}
    try:
        await asyncio.to_thread(command.upgrade, cfg, '0010_admin_v2')
        async with sessions.begin() as s:
            await AccessRepository(s).bootstrap([10001])
            await s.execute(text("""INSERT INTO employees(first_name,last_name,birth_day,birth_month,department)
                SELECT 'Пример', 'Сотрудник ' || lpad(i::text,6,'0'), 1+(i%28), 1+(i%12),
                    'Отдел ' || (i%20)::text FROM generate_series(1,20000) i"""))
            await s.execute(text("""INSERT INTO audit_logs(entity,entity_id,action,details)
                SELECT 'employee', (1+(i%20000))::text, 'updated', '{}'::jsonb
                FROM generate_series(1,80000) i"""))
            await s.execute(text('ANALYZE employees'))
            await s.execute(text('ANALYZE audit_logs'))
        counter = [0]
        def count(*args): counter[0] += 1
        event.listen(engine.sync_engine, 'before_cursor_execute', count)
        async def projection(legacy):
            times, counts = [], []
            for _ in range(13):
                async with sessions.begin() as s:
                    before = counter[0]; start = perf_counter()
                    actor = await AccessRepository(s).user(10001)
                    service = MiniAppService(s, actor)
                    people, total = await service.employees.search(10001, private=True)
                    output = [await service.employee(p.id) if legacy else await service.employee_projection(p) for p in people]
                    assert len(output) == 8 and total == 20000
                    times.append((perf_counter()-start)*1000); counts.append(counter[0]-before)
            return {'median_ms': round(median(times[1:]),3), 'queries': counts[-1]}
        async def plans():
            output = {}
            queries = {
                'employee_page': 'SELECT * FROM employees WHERE is_active IS true ORDER BY last_name,first_name,id LIMIT 8',
                'employee_history': "SELECT * FROM audit_logs WHERE entity='employee' AND entity_id='123' ORDER BY id DESC LIMIT 21",
            }
            async with sessions() as s:
                for name, sql in queries.items():
                    samples = [await s.scalar(text('EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) '+sql)) for _ in range(13)]
                    output[name] = {'median_ms': round(median(p[0]['Execution Time'] for p in samples[1:]),3),
                                    'explain': samples[-1]}
            return output
        results['before'] = {'projection': await projection(True), 'queries': await plans()}
        await asyncio.to_thread(command.upgrade, cfg, 'head')
        results['after'] = {'projection': await projection(False), 'queries': await plans()}
        Path('artifacts').mkdir(exist_ok=True)
        Path('artifacts/p1-benchmark.json').write_text(json.dumps(results, ensure_ascii=False, indent=2))
        print(json.dumps(results, ensure_ascii=False))
    finally:
        await engine.dispose()
        async with admin.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA {schema} CASCADE'))
        await admin.dispose()

if __name__ == '__main__':
    asyncio.run(main())
