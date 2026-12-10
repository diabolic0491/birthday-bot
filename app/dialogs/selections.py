from sqlalchemy import or_, select

from app.models import CorporateEvent, Employee, RecipientChat, Role, User
from app.repositories.access import AccessRepository
from app.services.access import AccessService
from app.services.calendar import CalendarService
from app.services.collections import CollectionService
from app.services.employees import EmployeeService
from app.services.reminders import ReminderService

STAFF = {Role.ADMIN, Role.MANAGER}


async def employees(session, actor_id, draft):
    rows, _ = await EmployeeService(session).search(
        actor_id, private=True, query=draft.get('query', ''), page=draft.get('choice_page', 0))
    return [(str(row.id), f'{row.last_name} {row.first_name} · №{row.id}') for row in rows]


async def users(session, actor_id, draft, *, staff=False, unlinked=False):
    access = AccessService(AccessRepository(session))
    await access.require(actor_id, private=True, roles=STAFF if staff else {Role.ADMIN})
    query = select(User, Employee).outerjoin(Employee, Employee.id == User.employee_id)
    if staff:
        query = query.where(User.role.in_(STAFF), User.is_active.is_(True),
                            or_(User.employee_id.is_(None), Employee.is_active.is_(True)))
    if unlinked:
        query = query.where(User.employee_id.is_(None))
    search = draft.get('query', '')
    if search:
        query = query.where(or_(Employee.first_name.icontains(search, autoescape=True),
                                Employee.last_name.icontains(search, autoescape=True)))
    rows = (await session.execute(query.order_by(User.id).offset(draft.get('choice_page', 0) * 8).limit(8))).all()
    return [(str(user.telegram_id),
             f'{person.last_name} {person.first_name}' if person else f'Аккаунт №{user.id} · {user.role.value}')
            for user, person in rows]


async def events(session, actor_id, draft):
    await CalendarService(session)._staff(actor_id, True)
    query = select(CorporateEvent).where(CorporateEvent.cancelled.is_(False))
    if draft.get('query'):
        query = query.where(CorporateEvent.title.icontains(draft['query'], autoescape=True))
    rows = await session.scalars(query.order_by(CorporateEvent.id).offset(draft.get('choice_page', 0) * 8).limit(8))
    return [(str(row.id), row.title) for row in rows]


async def recipients(session, actor_id, draft):
    await CalendarService(session)._staff(actor_id, True)
    query = select(RecipientChat).where(RecipientChat.enabled.is_(True)).order_by(RecipientChat.id)
    rows = await session.scalars(query.offset(draft.get('choice_page', 0) * 8).limit(8))
    service = ReminderService(session)
    return [(str(row.id), f'{"Личный получатель" if row.kind == "private" else "Группа"} №{row.id}')
            for row in rows if await service.eligible(row)]


async def collections(session, actor_id, draft):
    rows = await CollectionService(session).list(actor_id, private=True, status='all',
                                                 page=draft.get('choice_page', 0))
    return [(str(row['id']), row['title']) for row in rows]


async def members(session, actor_id, draft):
    rows = await CollectionService(session).participants(actor_id, draft['target'], private=True,
                                                         page=draft.get('choice_page', 0))
    return [(str(row['employee_id']), row['name']) for row in rows]
