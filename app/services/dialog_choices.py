from app.models import Role
from app.repositories.access import AccessRepository
from app.repositories.dialog_choices import DialogChoiceRepository
from app.services.access import AccessService, InvalidAction
from app.services.reminders import ReminderService


class DialogChoiceService:
    def __init__(self, session):
        self.session = session
        self.repo = DialogChoiceRepository(session)
        self.access = AccessService(AccessRepository(session))

    async def authorize(self, actor_id, private, query, page, *, staff=False):
        await self.access.require(actor_id, private=private,
                                  roles={Role.ADMIN, Role.MANAGER} if staff else {Role.ADMIN})
        if not isinstance(query, str) or len(query) > 100 or type(page) is not int or not 0 <= page <= 10000:
            raise InvalidAction

    async def users(self, actor_id, *, private, query='', page=0, staff=False, unlinked=False):
        await self.authorize(actor_id, private, query, page, staff=staff)
        rows = await self.repo.users(query, page, staff=staff, unlinked=unlinked)
        roles = {Role.ADMIN: 'администратор', Role.MANAGER: 'менеджер', Role.EMPLOYEE: 'сотрудник'}
        return [(str(user.telegram_id),
                 f'{person.last_name} {person.first_name} · №{user.id}' if person
                 else f'Telegram {user.telegram_id} · {roles[user.role]}') for user, person in rows]

    async def events(self, actor_id, *, private, query='', page=0):
        await self.authorize(actor_id, private, query, page, staff=True)
        return [(str(row.id), row.title) for row in await self.repo.events(query, page)]

    async def recipients(self, actor_id, *, private, page=0):
        await self.authorize(actor_id, private, '', page, staff=True)
        service = ReminderService(self.session)
        eligible = [(str(row.id), f'{"Личный получатель" if row.kind == "private" else "Группа"} №{row.id}')
                    for row in await self.repo.recipients() if await service.eligible(row)]
        return eligible[page * 8:page * 8 + 8]

    async def invitations(self, actor_id, *, private, page=0):
        await self.authorize(actor_id, private, '', page)
        now = await AccessRepository(self.session).now()
        result = []
        for row in await self.repo.invitations(page):
            status = 'использовано' if row.used_at else 'отозвано' if row.revoked_at else 'активно' if row.expires_at > now else 'истекло'
            result.append({'id': row.id, 'role': row.role, 'status': status})
        return result
