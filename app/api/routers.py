from typing import Annotated
from fastapi import APIRouter, Depends, Header, Query, Request
from sqlalchemy import select

from app.api.auth import exchange, digest, rate_limit, verify_init_data
from app.api.dependencies import Context, context
from app.api.errors import ApiError, conflict
from app.api.schemas import (Launch, SessionOutput, MeOutput, OwnProfile, ProfileWrite, ProfilePatch,
    Page, WishOutput, WishWrite, WishPatch, ErrorOutput, DateOutput, DirectoryBirthday)
from app.dates import format_date
from app.models import Role, RecipientChat
from app.repositories.access import AccessRepository
from app.services.profiles import ProfileService
from app.services.access import AccessDenied

router = APIRouter(responses={code: {'model': ErrorOutput} for code in (400,401,403,404,409,413,422,429,503)})
Ctx = Annotated[Context, Depends(context, scope='function')]
Identifier = Annotated[int, Query(ge=1, lt=2**31)]


@router.post('/auth/telegram', response_model=SessionOutput)
async def login(data: Launch, request: Request):
    sessions = request.app.state.sessions
    async with sessions() as clock:
        now = await AccessRepository(clock).now()
    identifier, _ = verify_init_data(data.init_data, request.app.state.settings.bot_token.get_secret_value(), now)
    await rate_limit(sessions, 'verified:' + digest(str(identifier)), 20)
    async with sessions.begin() as session:
        return await exchange(session, data.init_data, request.app.state.settings)



@router.post('/auth/logout')
async def logout(ctx: Ctx):
    ctx.login.revoked_at = await AccessRepository(ctx.session).now()
    return {'ok': True}


@router.get('/me', response_model=MeOutput)
async def me(ctx: Ctx):
    service = ctx.service
    today, _ = await service.today()
    roles = ctx.actor.role
    caps = ['profile', 'wishes'] if ctx.actor.employee_id is not None or roles == Role.EMPLOYEE else []
    if roles in {Role.ADMIN, Role.MANAGER} or ctx.actor.employee_id is not None:
        caps.append('birthdays')
    if roles in {Role.ADMIN, Role.MANAGER}:
        caps += ['staff', 'employees', 'calendar', 'import']
        if await ctx.session.scalar(service.reminders.repo.eligible_ids(enabled=False).where(RecipientChat.user_id == ctx.actor.id)):
            caps.append('notifications')
    if roles == Role.ADMIN:
        caps += ['admin', 'export', 'access']
    settings = ctx.request.app.state.settings
    return dict(role=roles.value, employee_id=ctx.actor.employee_id, capabilities=caps,
                local_date=today.isoformat(), display_date=format_date(today),
                display_name=settings.miniapp_display_name, bot_username=settings.miniapp_bot_username)


@router.get('/birthdays', response_model=Page[DirectoryBirthday])
async def birthday_directory(ctx: Ctx, page: int = Query(default=0, ge=0, le=10000)):
    from app.services.birthdays import BirthdayDirectory
    return await BirthdayDirectory(ctx.session).view(ctx.actor.telegram_id, private=True, page=page)


@router.get('/me/profile', response_model=OwnProfile | None)
async def own_profile(ctx: Ctx):
    return await ctx.service.profile()


@router.post('/me/profile', response_model=OwnProfile)
async def create_profile(data: ProfileWrite, ctx: Ctx):
    async def action():
        if await ctx.service.profile() is not None or data.version is not None:
            conflict()
        values = data.model_dump(exclude={'version'})
        await ProfileService(ctx.session).save(ctx.actor.telegram_id, values, private=True)
        return await ctx.service.profile()
    return await ctx.once(data.model_dump(), action)


@router.patch('/me/profile', response_model=OwnProfile)
async def patch_profile(data: ProfilePatch, ctx: Ctx):
    async def action():
        current = await ctx.service.profile()
        if current is None or current['version'] != data.version:
            conflict()
        await ProfileService(ctx.session).save(ctx.actor.telegram_id,
            data.model_dump(exclude_unset=True, exclude={'version'}), private=True, expected_version=data.version)
        return await ctx.service.profile()
    return await ctx.once(data.model_dump(exclude_unset=True), action)


def own(ctx):
    if ctx.actor.employee_id is None:
        raise ApiError(403, 'profile_required', 'Сначала заполни профиль.')
    return ctx.actor.employee_id


@router.get('/me/wishes', response_model=Page[WishOutput])
async def own_wishes(ctx: Ctx, page: int = Query(default=0, ge=0, le=10000)):
    return await ctx.service.wish_list(own(ctx), page)


@router.post('/me/wishes', response_model=WishOutput)
async def create_wish(data: WishWrite, ctx: Ctx):
    owner = own(ctx)
    async def action():
        return await ctx.service.wishes_write(owner, data.model_dump())
    return await ctx.once(data.model_dump(), action)


@router.get('/me/wishes/{identifier}', response_model=WishOutput)
async def get_wish(identifier: int, ctx: Ctx):
    return await ctx.service.wish(identifier, own(ctx))


@router.patch('/me/wishes/{identifier}', response_model=WishOutput)
async def update_wish(identifier: int, data: WishPatch, ctx: Ctx):
    owner = own(ctx)
    async def action():
        return await ctx.service.wishes_write(owner, data.model_dump(exclude_unset=True), identifier)
    return await ctx.once(data.model_dump(exclude_unset=True), action)


@router.delete('/me/wishes/{identifier}')
async def delete_wish(identifier: int, ctx: Ctx, revision: str = Query(max_length=100)):
    owner = own(ctx)
    async def action():
        current = await ctx.service.wish(identifier, owner)
        if current['revision'] != revision:
            conflict()
        await ctx.service.wishes.delete(ctx.actor.telegram_id, identifier, private=True)
        return {'ok': True}
    return await ctx.once({'revision': revision}, action)


from app.api.staff import router as staff_router
router.include_router(staff_router)

from app.api.modules import router as modules_router
router.include_router(modules_router)

from pydantic import BaseModel
class PublicConfig(BaseModel):
    bot_username: str

@router.get('/config',response_model=PublicConfig)
async def public_config(request: Request):
    return {'bot_username':request.app.state.settings.miniapp_bot_username}

@router.post('/me/profile/preview',response_model=DateOutput)
async def profile_preview(data: ProfileWrite,ctx: Ctx):
    values=ctx.service.employees._validate(data.model_dump(exclude={'version'}))
    return await ctx.service.dates(values)


from app.api.broadcasts import router as broadcast_router
router.include_router(broadcast_router)
