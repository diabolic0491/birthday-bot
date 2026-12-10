from app.services.collections import CollectionService
from app.services.dialog_choices import DialogChoiceService
from app.services.employees import EmployeeService


async def employees(session, actor_id, draft, exclude_id=None):
    rows, _ = await EmployeeService(session).search(
        actor_id, private=True, query=draft.get('query', ''), page=draft.get('choice_page', 0), exclude_id=exclude_id)
    return [(str(row.id), f'{row.last_name} {row.first_name} · №{row.id}') for row in rows]


async def users(session, actor_id, draft, *, staff=False, unlinked=False):
    return await DialogChoiceService(session).users(
        actor_id, private=True, query=draft.get('query', ''), page=draft.get('choice_page', 0),
        staff=staff, unlinked=unlinked)


async def events(session, actor_id, draft):
    return await DialogChoiceService(session).events(
        actor_id, private=True, query=draft.get('query', ''), page=draft.get('choice_page', 0))


async def recipients(session, actor_id, draft):
    return await DialogChoiceService(session).recipients(actor_id, private=True, page=draft.get('choice_page', 0))


async def members(session, actor_id, draft):
    rows = await CollectionService(session).participants(actor_id, draft['target'], private=True,
                                                         page=draft.get('choice_page', 0))
    return [(str(row['employee_id']), row['name']) for row in rows]
