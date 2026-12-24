"""Admin-only adapters for manual private messages, never call Telegram from API."""
from fastapi import APIRouter
from pydantic import BaseModel, Field, StrictInt, StrictBool

from app.api.staff import Admin
from app.api.schemas import Input
from app.api.errors import ApiError
from app.services.broadcasts import BroadcastService, BroadcastChanged, BroadcastBusy, MAX_TEXT, MAX_RECIPIENTS
from app.services.access import InvalidAction

router = APIRouter()


class BroadcastChoice(BaseModel):
    id: int
    name: str


class BroadcastStatus(BaseModel):
    id: int
    status: str
    count: int
    expires_at: str
    pending: int
    attempting: int
    sent: int
    error: int
    uncertain: int
    skipped: int


class BroadcastPreview(BroadcastStatus):
    text: str
    recipients: list[BroadcastChoice]


class BroadcastWrite(Input):
    text: str = Field(min_length=1, max_length=MAX_TEXT)
    recipients: list[StrictInt] = Field(min_length=1, max_length=MAX_RECIPIENTS)


class BroadcastConfirm(Input):
    confirmed: StrictBool


async def execute(call):
    try:
        return await call
    except BroadcastChanged:
        raise ApiError(409, 'broadcast_changed', 'Получатели или срок изменились. Сделай новый предпросмотр.') from None
    except BroadcastBusy:
        raise ApiError(409, 'broadcast_busy', 'Рассылка недоступна: дождись завершения и пяти минут между отправками или сократи список.') from None


@router.get('/admin/broadcasts/recipients', response_model=list[BroadcastChoice])
async def recipients(ctx: Admin):
    return await execute(BroadcastService(ctx.session).recipients(ctx.actor.telegram_id, private=True))


@router.post('/admin/broadcasts/preview', response_model=BroadcastPreview)
async def preview(data: BroadcastWrite, ctx: Admin):
    service = BroadcastService(ctx.session)
    async def action():
        return await execute(service.preview(ctx.actor.telegram_id, data.text, data.recipients, private=True))
    # Preview result contains text, so never persist it in idempotency records.
    return await ctx.once(data.model_dump(), action, secret=True)


@router.post('/admin/broadcasts/{identifier}/confirm', response_model=BroadcastStatus)
async def confirm(identifier: int, data: BroadcastConfirm, ctx: Admin):
    if not data.confirmed:
        raise InvalidAction
    service = BroadcastService(ctx.session)
    async def action():
        return await execute(service.confirm(ctx.actor.telegram_id, identifier, private=True))
    return await ctx.once({'confirmed': True}, action)


@router.post('/admin/broadcasts/{identifier}/cancel', response_model=BroadcastStatus)
async def cancel(identifier: int, ctx: Admin):
    service = BroadcastService(ctx.session)
    async def action():
        return await execute(service.cancel(ctx.actor.telegram_id, identifier, private=True))
    return await ctx.once({}, action)


@router.get('/admin/broadcasts/latest', response_model=BroadcastStatus | None)
async def latest(ctx: Admin):
    return await BroadcastService(ctx.session).latest(ctx.actor.telegram_id, private=True)


@router.get('/admin/broadcasts/{identifier}', response_model=BroadcastStatus)
async def status(identifier: int, ctx: Admin):
    return await BroadcastService(ctx.session).status(ctx.actor.telegram_id, identifier, private=True)
