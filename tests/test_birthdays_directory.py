from datetime import date
from types import SimpleNamespace
import pytest
import httpx

from app.models import Role
from app.services.birthdays import BirthdayDirectory, ordered_birthdays
from app.services.access import AccessDenied
from tests.test_access import register
from tests.test_api import api, client
from tests.test_employees import create
from tests.test_handlers import callback_update, sent_methods, telegram


def test_ordered_birthdays_exactly_once_and_leap_policy():
    people = [SimpleNamespace(id=i, first_name='Имя', last_name='Образец', birth_day=d, birth_month=m)
              for i, d, m in [(1, 25, 12), (2, 1, 1), (3, 29, 2), (4, 24, 12)]]
    dates = ordered_birthdays(people, date(2026, 12, 24), 'feb28')
    assert [(d.isoformat(), p.id) for d, p in dates] == [
        ('2026-12-24', 4), ('2026-12-25', 1), ('2027-01-01', 2), ('2027-02-28', 3)]
    assert ordered_birthdays(people, date(2026, 12, 24), 'mar1')[-1][0] == date(2027, 3, 1)


@pytest.mark.parametrize('role', list(Role))
async def test_all_roles_read_narrow_directory(db, api, role):
    own = await create(db, first_name='Свой', last_name='Пример', birth_day=16, birth_month=6,
                       birth_year=2001, department='Не выдавать', position='Не выдавать', comment='Не выдавать')
    admin = await create(db, first_name='Админ', last_name='Пример', birth_day=9, birth_month=1, telegram_id=10001)
    await register(db, 10002, role, employee_id=own.id)
    other = await create(db, first_name='Другой', last_name='Пример', birth_day=30, birth_month=10)
    archived = await create(db, first_name='Архив', birth_day=20, birth_month=12)
    await db.employees('set_active', 10001, archived.id, False, private=True)
    expected = {p.first_name for p in (own, admin, other)}
    async with client(api, 10002) as cli:
        me = (await cli.get('/api/v1/me')).json()
        assert 'birthdays' in me['capabilities']
        reply = await cli.get('/api/v1/birthdays')
        assert reply.status_code == 200, reply.text
        rows = reply.json()['items']
        assert {p['first_name'] for p in rows} == expected
        assert all(set(p) == {'first_name','last_name','birth_day','birth_month'} for p in rows)
        assert not reply.json()['has_more']
        if role == Role.EMPLOYEE:
            for path in ('/staff/birthdays?mode=all', '/staff/calendar', f'/staff/employees/{other.id}', f'/staff/employees/{other.id}/wishes'):
                assert (await cli.get('/api/v1'+path)).status_code == 403
        else:
            reply = await cli.get('/api/v1/staff/birthdays?mode=all&day=2026-12-24')
            assert reply.status_code == 200, reply.text
            assert [r['first_name'] for r in reply.json()['items']] == ['Админ', 'Свой', 'Другой']


async def test_directory_denies_anonymous_unlinked_group_and_archived(db, api, telegram):
    await register(db, 10002)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api), base_url='https://example.invalid') as cli:
        assert (await cli.get('/api/v1/birthdays')).status_code == 401
    async with client(api, 10002) as cli:
        assert (await cli.get('/api/v1/birthdays')).status_code == 403
    own = await create(db, telegram_id=10002, first_name='Вымышленный')
    other = await create(db, first_name='Проверочный', birth_year=2000, comment='Секрет')
    bot, dispatcher = telegram
    await dispatcher.feed_update(bot, callback_update(actor=10002, data='ux:birthdays_public::0'))
    result = sent_methods(bot)[-1]
    assert 'Вымышленный' in result.text and 'Проверочный' in result.text
    assert 'Секрет' not in result.text and '2000' not in result.text
    assert all(not b.callback_data.startswith('emp:') for row in result.reply_markup.inline_keyboard for b in row)
    await dispatcher.feed_update(bot, callback_update(actor=10002, data='ux:birthdays_public::0', private=False))
    assert 'Доступ запрещён' in sent_methods(bot)[-1].text
    await db.employees('set_active', 10001, own.id, False, private=True)
    async with db.sessions() as session:
        with pytest.raises(AccessDenied):
            await BirthdayDirectory(session).view(10002, private=True)


async def test_directory_pages_stable_and_no_omissions(db, api):
    for i in range(9):
        await create(db, first_name=f'Имя{i}', birth_day=i+1, birth_month=1)
    async with client(api) as cli:
        first = (await cli.get('/api/v1/birthdays')).json()
        second = (await cli.get('/api/v1/birthdays?page=1')).json()
        assert len(first['items']) == 8 and first['has_more']
        assert len(second['items']) == 1 and not second['has_more']
        assert len({p['first_name'] for p in first['items'] + second['items']}) == 9
