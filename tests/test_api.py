from contextlib import asynccontextmanager
import hashlib
import hmac
import json
from datetime import datetime, timezone, timedelta
from urllib.parse import urlencode
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import select, update

from app.api.auth import verify_init_data
from app.api.errors import ApiError
from app.api.main import create_app
from app.config import Settings
from app.models import ApiSession, Employee, Role, User
from tests.test_access import register
from tests.test_employees import create

TOKEN = '123456:synthetic_test_token'


def signed(actor=10001, timestamp=None, **extra):
    values = {'user': json.dumps({'id': actor, 'first_name': 'Синтетика'}, separators=(',', ':')),
              'auth_date': str(timestamp or int(datetime.now(timezone.utc).timestamp())), **extra}
    secret = hmac.new(b'WebAppData', TOKEN.encode(), hashlib.sha256).digest()
    values['hash'] = hmac.new(secret, '\n'.join(f'{k}={v}' for k,v in sorted(values.items())).encode(), hashlib.sha256).hexdigest()
    return urlencode(values)


@pytest.fixture
def api(db):
    settings = Settings(_env_file=None, bot_token=TOKEN, postgres_password='synthetic', miniapp_enabled=True,
                        miniapp_url='https://example.invalid', miniapp_bot_username='synthetic_test_bot')
    return create_app(settings, db.sessions)


@asynccontextmanager
async def client(api, actor=10001):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api), base_url='https://example.invalid') as cli:
        result = await cli.post('/api/v1/auth/telegram', json={'init_data': signed(actor)})
        assert result.status_code == 200, result.text
        cli.headers['Authorization'] = 'Bearer ' + result.json()['access_token']
        yield cli


def key():
    return {'Idempotency-Key': str(uuid4())}


@pytest.mark.parametrize('bad', ['tamper', 'expired', 'future', 'duplicate', 'malformed', 'group', 'signature_tamper'])
def test_init_data_strict_verification(bad):
    raw = signed()
    if bad == 'tamper': raw = raw.replace('10001', '10002')
    if bad == 'expired': raw = signed(timestamp=int((datetime.now(timezone.utc)-timedelta(minutes=6)).timestamp()))
    if bad == 'future': raw = signed(timestamp=int((datetime.now(timezone.utc)+timedelta(seconds=40)).timestamp()))
    if bad == 'duplicate': raw += '&auth_date=1'
    if bad == 'malformed': raw += '&x=%Q'
    if bad == 'group': raw = signed(chat_type='group')
    if bad == 'signature_tamper': raw = signed(signature='synthetic') + '&signature=other'
    with pytest.raises(ApiError): verify_init_data(raw, TOKEN, datetime.now(timezone.utc))


def test_display_name_default_and_explicit_configuration(monkeypatch):
    monkeypatch.delenv('MINIAPP_DISPLAY_NAME', raising=False)
    kwargs = dict(_env_file=None, bot_token=TOKEN, postgres_password='synthetic')
    assert Settings(**kwargs).miniapp_display_name == 'Example Team'
    monkeypatch.setenv('MINIAPP_DISPLAY_NAME', 'Synthetic Organization')
    assert Settings(**kwargs).miniapp_display_name == 'Synthetic Organization'


async def test_public_config_uses_explicit_display_name(db, monkeypatch):
    monkeypatch.setenv('MINIAPP_DISPLAY_NAME', 'Synthetic Organization')
    settings = Settings(_env_file=None, bot_token=TOKEN, postgres_password='synthetic',
                        miniapp_enabled=True, miniapp_url='https://example.invalid')
    app = create_app(settings, db.sessions)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='https://example.invalid') as cli:
        response = await cli.get('/api/v1/config')
        assert response.status_code == 200
        assert response.json()['display_name'] == 'Synthetic Organization'


def test_additional_signed_fields_preserved():
    assert verify_init_data(signed(signature='synthetic', chat_join_request_query_id='synthetic'), TOKEN,
                            datetime.now(timezone.utc))[0] == 10001


async def test_auth_unknown_expired_logout_and_no_payload_leaks(db, api):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api), base_url='https://example.invalid') as cli:
        response = await cli.post('/api/v1/auth/telegram', json={'init_data': signed(99999)})
        assert response.status_code == 403 and '99999' not in response.text
        assert (await cli.get('/api/v1/me')).status_code == 401
        assert (await cli.get('/api/v1/collections')).status_code == 404
        assert (await cli.get('/docs')).status_code == 404
        assert (await cli.post('/api/v1/auth/telegram', json={'init_data': signed()}, headers={'Origin':'https://evil.invalid'})).status_code == 403
    async with client(api) as cli:
        assert (await cli.get('/api/v1/me')).json()['role'] == 'admin'
        assert (await cli.post('/api/v1/auth/logout')).status_code == 200
        assert (await cli.get('/api/v1/me')).status_code == 401
    async with db.sessions() as session:
        rows = list(await session.scalars(select(ApiSession)))
        assert len(rows) == 1 and rows[0].revoked_at and len(rows[0].digest) == 64


async def test_employee_profile_and_wish_idempotency_versions_and_idor(db, api):
    await register(db, 10002)
    other = await create(db)
    foreign = await db.wishlists('create', 10001, {'title':'Чужое'}, employee_id=other.id, private=True)
    async with client(api, 10002) as cli:
        data = {'first_name':'Анна', 'last_name':'Примерова', 'birth_day':29, 'birth_month':2}
        headers = key()
        first = await cli.post('/api/v1/me/profile', json=data, headers=headers)
        assert first.status_code == 200, first.text
        assert (await cli.post('/api/v1/me/profile', json=data, headers=headers)).json() == first.json()
        assert (await cli.post('/api/v1/me/profile', json={**data,'first_name':'Другое'}, headers=headers)).status_code == 409
        version = first.json()['version']
        assert (await cli.patch('/api/v1/me/profile', json={'version':version,'department':'forbidden'}, headers=key())).status_code == 422
        assert (await cli.patch('/api/v1/me/profile', json={'version':version,'first_name':'Обновлено'},headers=key())).status_code == 200
        assert (await cli.patch('/api/v1/me/profile', json={'version':version,'first_name':'stale'},headers=key())).status_code == 409
        headers=key()
        wish = await cli.post('/api/v1/me/wishes', json={'title':'Книга'},headers=headers)
        assert wish.status_code == 200, wish.text
        assert wish.json()['estimated_cost'] is None
        assert (await cli.post('/api/v1/me/wishes', json={'title':'Книга'},headers=headers)).json() == wish.json()
        edited = await cli.patch(f'/api/v1/me/wishes/{wish.json()["id"]}', json={'revision':wish.json()['revision'],'estimated_cost':'0'}, headers=key())
        assert edited.status_code == 200 and edited.json()['estimated_cost'] == '0.00'
        assert (await cli.patch(f'/api/v1/me/wishes/{foreign}',json={'title':'Подмена','revision':'x'}, headers=key())).status_code == 403
        for path in ('/staff/employees','/staff/calendar','/admin/settings'):
            assert (await cli.get('/api/v1'+path)).status_code in (403,404)
        assert (await cli.get('/api/v1/me')).headers['cache-control'] == 'no-store'


async def test_session_never_revives_after_role_change(db, api):
    await register(db, 10002, Role.MANAGER)
    async with client(api,10002) as cli:
        assert (await cli.get('/api/v1/me')).status_code == 200
        await db.call('change_user',10001,10002,role=Role.EMPLOYEE,private=True)
        await db.call('change_user',10001,10002,role=Role.MANAGER,private=True)
        assert (await cli.get('/api/v1/me')).status_code == 401


async def test_launch_replay_bounded_and_no_mass_assignment(db, api):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api),base_url='https://example.invalid') as cli:
        raw=signed()
        for _ in range(5):
            assert (await cli.post('/api/v1/auth/telegram',json={'init_data':raw})).status_code == 200
        assert (await cli.post('/api/v1/auth/telegram',json={'init_data':raw})).status_code == 429
        result=await cli.post('/api/v1/auth/telegram',json={'init_data':raw,'role':'admin'})
        assert result.status_code == 422 and raw not in result.text


def test_replay_digest_is_canonical_across_url_encoding_and_order():
    from urllib.parse import parse_qsl, quote
    raw = signed()
    reversed_raw = urlencode(list(reversed(parse_qsl(raw))), quote_via=quote)
    now = datetime.now(timezone.utc)
    assert verify_init_data(raw,TOKEN,now) == verify_init_data(reversed_raw,TOKEN,now)


async def test_auth_and_mutation_do_not_require_second_pool_slot(db, api):
    import asyncio
    from app.db import create_database
    await register(db,10002)
    engine,sessions=create_database(db.engine.url,connect_args=db.config.attributes['connect_args'],
                                    pool_size=1,max_overflow=0,pool_timeout=1)
    small=create_app(api.state.settings,sessions)
    async def scenario():
        async with client(small,10002) as cli:
            response=await cli.post('/api/v1/me/profile',json={'first_name':'Анна','last_name':'Примерова',
                'birth_day':1,'birth_month':1},headers=key())
            assert response.status_code == 200,response.text
    try:
        await asyncio.wait_for(scenario(),5)
    finally:
        await engine.dispose()
