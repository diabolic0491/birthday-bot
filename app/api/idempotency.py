import hashlib
import json
from datetime import timedelta
from uuid import UUID

from sqlalchemy import select
from app.api.errors import ApiError
from app.models import ApiRequest
from app.repositories.access import AccessRepository


async def once(session, actor, operation, key, payload, action, *, secret=False):
    try:
        key = str(UUID(key))
    except (ValueError, TypeError, AttributeError):
        raise ApiError(400, 'idempotency_required', 'Повтори действие с нового экрана.') from None
    await AccessRepository(session).lock_changes()
    fingerprint = hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False,
                                            separators=(',', ':'), default=str).encode()).hexdigest()
    row = await session.scalar(select(ApiRequest).where(ApiRequest.actor_id == actor.id,
        ApiRequest.operation == operation, ApiRequest.key == key))
    if row:
        if row.payload_digest != fingerprint:
            raise ApiError(409, 'key_conflict', 'Запрос изменился. Проверь данные и подтверди снова.')
        if secret:
            raise ApiError(409, 'secret_already_issued', 'Действие уже выполнено. Проверь список и создай новое по подтверждению.')
        return row.result
    result = await action()
    session.add(ApiRequest(actor_id=actor.id, operation=operation, key=key, payload_digest=fingerprint,
        result=None if secret else result, expires_at=await AccessRepository(session).now() + timedelta(days=1)))
    return result
