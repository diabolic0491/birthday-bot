from typing import Annotated
from zoneinfo import ZoneInfo
from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select

from app.api.dependencies import Context, context
from app.api.errors import conflict, ApiError
from app.api.schemas import (Page, EmployeeWrite, EmployeePatch, WishWrite, WishPatch, WishOutput,
    VersionInput, Confirmation, LinkWrite, InvitationWrite, AccessWrite)
from app.api.staff_schemas import (BirthdayOutput, EmployeeDetail, InvitationCreated, InvitationOutput,
    OkOutput, OverviewOutput, TokenOutput, UserOutput, EmployeeList, DashboardOutput)
from app.dates import format_date, next_birthday
from app.models import Employee, Invitation, Role, User
from app.repositories.dialog_choices import DialogChoiceRepository
from app.repositories.events import EventRepository
from app.services.access import AccessDenied, InvalidAction
from app.services.miniapp import STAFF, revision

router = APIRouter()


async def staff_context(ctx: Annotated[Context, Depends(context, scope='function')]):
    await ctx.service.require(STAFF)
    return ctx


async def admin_context(ctx: Annotated[Context, Depends(context, scope='function')]):
    await ctx.service.require({Role.ADMIN})
    return ctx


Staff = Annotated[Context, Depends(staff_context)]
Admin = Annotated[Context, Depends(admin_context)]


async def detail(ctx, identifier):
    data = await ctx.service.employee(identifier)
    linked = await ctx.service.employees.access_repo.employee_user(identifier)
    admin = ctx.actor.role == Role.ADMIN
    last_admin = bool(linked and linked.role == Role.ADMIN and linked.is_active and data['is_active']
                      and await ctx.service.employees.access_repo.active_admin_count() <= 1)
    can_delete = admin and not last_admin
    if can_delete:
        try:
            await ctx.service.employees._deletable(identifier)
        except InvalidAction:
            can_delete = False
    return data | dict(can_archive=not last_admin and (admin or not linked or linked.role != Role.ADMIN),
                       can_delete=can_delete, can_link=admin and data['is_active'],
                       linked_account=str(linked.telegram_id) if admin and linked else None)


@router.get('/staff/overview', response_model=OverviewOutput)
async def overview(ctx: Staff):
    today, policy = await ctx.service.today()
    people = await EventRepository(ctx.session).birthdays()
    people.sort(key=lambda p: (next_birthday(p.birth_day,p.birth_month,today,policy),p.last_name,p.first_name,p.id))
    ids = [p.id for p in people[:3]]
    rows = {p.id: p for p in await ctx.session.scalars(select(Employee).where(Employee.id.in_(ids)))}
    return dict(items=[await ctx.service.employee_projection(rows[i]) for i in ids],
                local_date=today.isoformat(), display_date=format_date(today))


@router.get('/staff/dashboard', response_model=DashboardOutput)
async def dashboard(ctx: Staff):
    from app.services.dashboard import DashboardService
    return await DashboardService(ctx.session).overview(ctx.actor.telegram_id, private=True)


@router.get('/staff/employee-departments', response_model=list[str])
async def departments(ctx: Staff):
    return await ctx.service.employees.departments(ctx.actor.telegram_id, private=True)


@router.get('/staff/birthdays', response_model=Page[BirthdayOutput])
@router.get('/staff/summary', response_model=Page[BirthdayOutput])
async def birthdays(ctx: Staff, mode: str = Query(default='upcoming', pattern='^(all|upcoming|month)$'),
                    day: date | None = None, page: int = Query(default=0,ge=0,le=10000)):
    return await ctx.service.birthdays(mode, day, page)


@router.get('/staff/employees', response_model=EmployeeList)
async def employees(ctx: Staff, q: str = Query(default='',max_length=100),
                    status: str = Query(default='active',pattern='^(active|archived|all)$'),
                    page: int = Query(default=0,ge=0,le=10000),
                    department: str | None = Query(default=None,min_length=1,max_length=200),
                    sort: str = Query(default='name',pattern='^(name|name_desc|department|hired)$'),
                    duplicates: bool = False):
    people,total = await ctx.service.employees.search(ctx.actor.telegram_id,private=True,query=q,status=status,page=page,
        department=department,sort=sort,duplicates=duplicates)
    return dict(items=[await ctx.service.employee_projection(p) for p in people],total=total,page=page,has_more=(page+1)*8<total)


@router.post('/staff/employees', response_model=EmployeeDetail)
async def add_employee(data: EmployeeWrite, ctx: Staff):
    async def action():
        if data.version is not None:
            conflict()
        person=await ctx.service.employees.create(ctx.actor.telegram_id,data.model_dump(exclude={'version'}),private=True)
        return await detail(ctx,person.id)
    return await ctx.once(data.model_dump(),action)


@router.get('/staff/employees/{identifier}', response_model=EmployeeDetail)
async def employee(identifier: int, ctx: Staff):
    return await detail(ctx,identifier)


@router.patch('/staff/employees/{identifier}', response_model=EmployeeDetail)
async def update_employee(identifier: int, data: EmployeePatch, ctx: Staff):
    async def action():
        person=await ctx.service.employees.get(ctx.actor.telegram_id,identifier,private=True)
        if person.version != data.version:
            conflict()
        await ctx.service.employees.update(ctx.actor.telegram_id,identifier,
            data.model_dump(exclude_unset=True,exclude={'version'}),private=True)
        return await detail(ctx,identifier)
    return await ctx.once(data.model_dump(exclude_unset=True),action)


@router.post('/staff/employees/{identifier}/archive', response_model=OkOutput)
@router.post('/staff/employees/{identifier}/restore', response_model=OkOutput)
async def archive(identifier: int, data: VersionInput, ctx: Staff):
    async def action():
        person=await ctx.service.employees.get(ctx.actor.telegram_id,identifier,private=True)
        if person.version != data.version:
            conflict()
        await ctx.service.employees.set_active(ctx.actor.telegram_id,identifier,
            ctx.request.url.path.endswith('/restore'),private=True)
        return {'ok':True}
    return await ctx.once(data.model_dump(),action)


@router.post('/staff/employees/{identifier}/link', response_model=OkOutput)
async def link(identifier: int, data: LinkWrite, ctx: Admin):
    async def action():
        person=await ctx.service.employees.get(ctx.actor.telegram_id,identifier,private=True)
        if person.version != data.version:
            conflict()
        await ctx.service.employees.update(ctx.actor.telegram_id,identifier,
            {'telegram_id':int(data.telegram_id) if data.telegram_id else None},private=True)
        return {'ok':True}
    return await ctx.once(data.model_dump(),action)


@router.post('/staff/employees/{identifier}/delete-preview', response_model=TokenOutput)
async def deletion_preview(identifier: int, data: VersionInput, ctx: Admin):
    async def action():
        person=await ctx.service.employees.get(ctx.actor.telegram_id,identifier,private=True)
        if person.version != data.version:
            conflict()
        _,token=await ctx.service.employees.request_delete(ctx.actor.telegram_id,identifier,private=True)
        return {'token':token}
    return await ctx.once(data.model_dump(),action,secret=True)


@router.post('/staff/employees/{identifier}/delete-confirm', response_model=OkOutput)
async def deletion_confirm(identifier: int, data: Confirmation, ctx: Admin):
    async def action():
        from app.api.auth import digest
        row=await ctx.service.employees.repo.deletion(digest(data.token))
        if row is None or row.employee_id != identifier or row.actor_id != ctx.actor.id:
            raise AccessDenied
        person=await ctx.service.employees.get(ctx.actor.telegram_id,identifier,private=True)
        if row.employee_version != person.version:
            conflict()
        await ctx.service.employees.confirm_delete(ctx.actor.telegram_id,data.token,private=True)
        return {'ok':True}
    return await ctx.once(data.model_dump(),action)


async def wish_owner(ctx, owner):
    await ctx.service.wishes._target(ctx.actor,owner,write=True)
    return owner


@router.get('/staff/employees/{owner}/wishes', response_model=Page[WishOutput])
async def wishes(owner: int, ctx: Staff, page: int = Query(default=0,ge=0,le=10000)):
    return await ctx.service.wish_list(await wish_owner(ctx,owner),page)


@router.get('/staff/employees/{owner}/wishes/{identifier}', response_model=WishOutput)
async def wish(owner: int, identifier: int, ctx: Staff):
    return await ctx.service.wish(identifier,await wish_owner(ctx,owner))


@router.post('/staff/employees/{owner}/wishes', response_model=WishOutput)
async def add_wish(owner: int, data: WishWrite, ctx: Staff):
    await wish_owner(ctx,owner)
    async def action():
        return await ctx.service.wishes_write(await wish_owner(ctx,owner),data.model_dump())
    return await ctx.once(data.model_dump(),action)


@router.patch('/staff/employees/{owner}/wishes/{identifier}', response_model=WishOutput)
async def patch_wish(owner: int, identifier: int, data: WishPatch, ctx: Staff):
    await wish_owner(ctx,owner)
    async def action():
        return await ctx.service.wishes_write(await wish_owner(ctx,owner),data.model_dump(exclude_unset=True),identifier)
    return await ctx.once(data.model_dump(exclude_unset=True),action)


@router.delete('/staff/employees/{owner}/wishes/{identifier}', response_model=OkOutput)
async def delete_wish(owner: int, identifier: int, ctx: Staff, revision: str = Query(max_length=100)):
    await wish_owner(ctx,owner)
    async def action():
        item=await ctx.service.wish(identifier,await wish_owner(ctx,owner))
        if item['revision'] != revision:
            conflict()
        await ctx.service.wishes.delete(ctx.actor.telegram_id,identifier,private=True)
        return {'ok':True}
    return await ctx.once({'revision':revision},action)


@router.get('/admin/users', response_model=Page[UserOutput])
async def users(ctx: Admin, q: str = Query(default='',max_length=100),page: int = Query(default=0,ge=0,le=10000)):
    return await ctx.service.users(page,q)


@router.get('/staff/choices/users', response_model=Page[UserOutput])
async def staff_choices(ctx: Staff, page: int = Query(default=0,ge=0,le=10000)):
    return await ctx.service.users(page,staff=True)


@router.patch('/admin/users/{identifier}', response_model=OkOutput)
async def access(identifier: str, data: AccessWrite, ctx: Admin):
    if not identifier.isascii() or not identifier.isdigit() or not 0<int(identifier)<2**63:
        raise InvalidAction
    async def action():
        target=await ctx.service.employees.access_repo.user(int(identifier))
        if target is None:
            raise AccessDenied
        if revision([target.role.value,target.is_active,target.employee_id,target.access_epoch]) != data.revision:
            conflict()
        await ctx.service.access.change_user(ctx.actor.telegram_id,int(identifier),private=True,
            role=Role(data.role) if data.role else None,active=data.active)
        return {'ok':True}
    return await ctx.once(data.model_dump(exclude_unset=True),action)


@router.get('/admin/invitations', response_model=Page[InvitationOutput])
async def invitations(ctx: Admin, page: int = Query(default=0,ge=0,le=10000)):
    rows=await DialogChoiceRepository(ctx.session).invitations(page)
    now=await ctx.service.employees.access_repo.now()
    settings=await ctx.service.reminders.repo.settings()
    def item(row):
        expires=row.expires_at.astimezone(ZoneInfo(settings.timezone))
        return dict(id=row.id,role=row.role.value,employee_id=row.employee_id,
            status='used' if row.used_at else 'revoked' if row.revoked_at else 'expired' if row.expires_at<=now else 'active',
            expires_at=row.expires_at.isoformat(),display_expiry=format_date(expires.date())+f' {expires:%H:%M}')
    return dict(items=[item(row) for row in rows],page=page,has_more=len(rows)==8)


@router.post('/admin/invitations', response_model=InvitationCreated)
async def invitation(data: InvitationWrite, ctx: Admin):
    async def action():
        username=ctx.request.app.state.settings.miniapp_bot_username
        if not username:
            raise ApiError(503,'not_configured','Ссылка бота пока не настроена.')
        row,token=await ctx.service.access.create_invitation(ctx.actor.telegram_id,Role(data.role),private=True,
            employee_id=data.employee_id,hours=data.hours)
        settings=await ctx.service.reminders.repo.settings()
        expiry=row.expires_at.astimezone(ZoneInfo(settings.timezone))
        return dict(id=row.id,url=f'https://t.me/{username}?start={token}',display_expiry=format_date(expiry.date())+f' {expiry:%H:%M}')
    return await ctx.once(data.model_dump(),action,secret=True)


@router.post('/admin/invitations/{identifier}/revoke', response_model=OkOutput)
async def revoke(identifier: int, ctx: Admin):
    async def action():
        if not 0<identifier<2**31:
            raise InvalidAction
        await ctx.service.access.revoke_invitation(ctx.actor.telegram_id,identifier,private=True)
        return {'ok':True}
    return await ctx.once({},action)


@router.get('/admin/choices/employees', response_model=Page[BirthdayOutput])
async def invitable(ctx: Admin,q: str=Query(default='',max_length=100),page: int=Query(default=0,ge=0,le=10000)):
    rows,total=await ctx.service.employees.repo.invitable(q,page)
    return dict(items=[await ctx.service.employee(p.id) for p in rows],page=page,has_more=(page+1)*8<total)


@router.get('/admin/choices/users', response_model=Page[UserOutput])
async def unlinked_users(ctx: Admin,q: str=Query(default='',max_length=100),page: int=Query(default=0,ge=0,le=10000)):
    return await ctx.service.users(page,q,unlinked=True)
