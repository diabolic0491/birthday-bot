import hashlib
import hmac
import json
import re
import secrets
from datetime import timedelta
from urllib.parse import parse_qsl

from sqlalchemy import delete, select, text
from sqlalchemy.dialects.postgresql import insert

from app.api.errors import ApiError
from app.models import ApiLaunch, ApiRateBucket, ApiRequest, ApiSession, User
from app.repositories.access import AccessRepository
from app.services.access import AccessDenied, AccessService


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def verify_init_data(raw, token, now):
    """HMAC WebAppData: hash excluded; signature is included when supplied."""
    try:
        if not isinstance(raw, str) or not 1 <= len(raw.encode()) <= 8192 or re.search(r'%(?![0-9a-fA-F]{2})', raw):
            raise ValueError
        pairs = parse_qsl(raw, strict_parsing=True, keep_blank_values=True, encoding='utf-8', errors='strict', max_num_fields=32)
        data = dict(pairs)
        if (len(data) != len(pairs) or not {'hash', 'auth_date', 'user'} <= data.keys()
                or any(not re.fullmatch(r'[a-z_][a-z0-9_]{0,63}', key) for key in data)
                or any('\n' in value or '\r' in value for value in data.values())):
            raise ValueError
        supplied = data.pop('hash')
        if not re.fullmatch('[a-fA-F0-9]{64}', supplied):
            raise ValueError
        check = '\n'.join(f'{key}={value}' for key, value in sorted(data.items()))
        secret = hmac.new(b'WebAppData', token.encode(), hashlib.sha256).digest()
        expected = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, supplied.lower()):
            raise ValueError
        timestamp = int(data['auth_date'])
        if not re.fullmatch('[0-9]{1,12}', data['auth_date']) or not -30 <= now.timestamp() - timestamp <= 300:
            raise ValueError
        user = json.loads(data['user'])
        identifier = user['id']
        if type(identifier) is not int or not 0 < identifier < 2**52 or user.get('is_bot', False):
            raise ValueError
        if data.get('chat_type') not in (None, '', 'private', 'sender') or 'chat' in data:
            raise ValueError
        return identifier, digest(check + '\n' + expected)
    except (ValueError, KeyError, TypeError, UnicodeError, OverflowError):
        raise ApiError(401, 'invalid_launch', 'Открой приложение заново из личного чата бота.') from None


async def rate_limit(sessions, key, limit):
    # Its own short transaction persists failed attempts; keys contain hashes, never PII.
    async with sessions.begin() as session:
        now = await AccessRepository(session).now()
        bucket = f'{key}:{int(now.timestamp()) // 60}'
        stmt = insert(ApiRateBucket).values(key=bucket, count=1, expires_at=now + timedelta(minutes=2))
        count = await session.scalar(stmt.on_conflict_do_update(
            index_elements=[ApiRateBucket.key], set_={'count': ApiRateBucket.count + 1}).returning(ApiRateBucket.count))
    if count > limit:
        raise ApiError(429, 'rate_limited', 'Слишком много запросов. Попробуй через минуту.')


async def cleanup(session, now):
    # Bounded batches; invoked with auth exchange, no additional notification scheduler.
    for model, column in ((ApiSession, ApiSession.digest), (ApiLaunch, ApiLaunch.digest),
                          (ApiRequest, ApiRequest.id), (ApiRateBucket, ApiRateBucket.key)):
        keys = select(column).where(model.expires_at < now).limit(100)
        await session.execute(delete(model).where(column.in_(keys)))


async def exchange(session, raw, settings):
    await session.execute(text("SET LOCAL lock_timeout = '3s'"))
    repo = AccessRepository(session)
    await repo.lock_changes()
    now = await repo.now()
    identifier, launch_digest = verify_init_data(raw, settings.bot_token.get_secret_value(), now)
    try:
        actor = await AccessService(repo).require(identifier, private=True)
    except AccessDenied:
        raise ApiError(403, 'not_invited', 'Попроси руководителя прислать приглашение.') from None
    await cleanup(session, now)
    launch = await session.get(ApiLaunch, launch_digest)
    if launch is None:
        launch = ApiLaunch(digest=launch_digest, count=1, expires_at=now + timedelta(minutes=6))
        session.add(launch)
    elif launch.count >= 5:
        raise ApiError(429, 'launch_replayed', 'Открой приложение заново из Telegram.')
    else:
        launch.count += 1
    token = secrets.token_urlsafe(32)
    expiry = now + timedelta(minutes=settings.miniapp_session_minutes)
    session.add(ApiSession(digest=digest(token), user_id=actor.id, access_epoch=actor.access_epoch, expires_at=expiry))
    return {'access_token': token, 'expires_at': expiry.isoformat(), 'token_type': 'bearer'}


async def authenticate(session, authorization, *, lock=True):
    if not authorization or not re.fullmatch(r'Bearer [A-Za-z0-9_-]{43}', authorization):
        raise ApiError(401, 'session_expired', 'Открой приложение заново.')
    repo = AccessRepository(session)
    if lock:
        await repo.lock_changes()  # Same order as access changes, before session/actor reads.
    row = await session.get(ApiSession, digest(authorization[7:]), populate_existing=True)
    now = await repo.now()
    if row is None or row.revoked_at is not None or row.expires_at <= now:
        raise ApiError(401, 'session_expired', 'Открой приложение заново.')
    actor = await session.get(User, row.user_id, populate_existing=True)
    if actor is None or actor.access_epoch != row.access_epoch:
        raise ApiError(401, 'session_expired', 'Открой приложение заново.')
    try:
        actor = await AccessService(repo).require(actor.telegram_id, private=True)
    except AccessDenied:
        raise ApiError(401, 'session_expired', 'Открой приложение заново.') from None
    return actor, row
