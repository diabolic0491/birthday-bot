
from aiogram.types import InlineKeyboardMarkup

from app.dialogs.core import DialogConflict, button
from app.employee_views import card_keyboard
from app.models import Role
from app.repositories.access import AccessRepository
from app.services.access import AccessService
from app.services.collections import CollectionService
from app.services.employees import EmployeeService
from app.services.wishlists import WishlistService


class ConfirmationForm:
    fields = ()
    title = 'Подтверждение'

    def __init__(self, action):
        self.action = action

    async def authorize(self, session, actor_id, private, draft=None):
        target = draft['target'] if draft else None
        if self.action.startswith('employee_'):
            await EmployeeService(session)._authorize(actor_id, private)
            if target:
                await EmployeeService(session).get(actor_id, target, private=private)
        elif self.action.startswith('wish_'):
            service = WishlistService(session)
            actor = await service._authorize(actor_id, private)
            if target:
                await service._item(actor, target, write=True)
        elif self.action.startswith('collection_'):
            service = CollectionService(session)
            actor = await service.authorize(actor_id, private,
                                            staff=self.action not in ('collection_join', 'collection_optout'))
            if target:
                await service._get(actor, target)
        elif self.action == 'event_cancel':
            from app.services.calendar import CalendarService
            await CalendarService(session)._staff(actor_id, private)
            if target:
                await CalendarService(session).inspect(actor_id, target, private=private)
        else:
            await AccessService(AccessRepository(session)).require(actor_id, private=private, roles={Role.ADMIN})

    async def initial(self, session, actor_id, private, target):
        await self.authorize(session, actor_id, private, {'target': target})
        snapshot = None
        if self.action.startswith('employee_'):
            snapshot = (await EmployeeService(session).get(actor_id, target, private=private)).version
        if self.action == 'wish_delete':
            service = WishlistService(session)
            actor = await service._authorize(actor_id, private)
            item, _ = await service._item(actor, target, write=True)
            snapshot = item.updated_at.isoformat()
        if self.action == 'event_cancel':
            from app.dialogs.events import EventEditForm
            snapshot, _ = await EventEditForm().initial(session, actor_id, private, target)
        return {}, snapshot

    async def preview(self, session, draft):
        labels = {
            'employee_archive': 'Архивировать сотрудника? Его доступ и новые уведомления будут отключены.',
            'employee_restore': 'Восстановить карточку сотрудника?',
            'wish_delete': 'Удалить пожелание?',
            'event_cancel': 'Отменить событие и его будущие напоминания?',
            'collection_close': 'Закрыть сбор? Новые взносы и напоминания прекратятся.',
            'collection_archive': 'Архивировать закрытый сбор?',
            'collection_join': 'Присоединиться к участию в сборе?',
            'collection_optout': 'Отказаться от участия? Ранее учтённые деньги сохранятся.',
            'invitation_revoke': 'Отозвать неиспользованное приглашение?',
        }
        if self.action == 'collection_remind':
            count = await CollectionService(session).reminder_count(draft['actor_id'], draft['target'], private=True)
            return f'Запланировать личные напоминания? Разрешённых адресатов сейчас — {count}.'
        context = ''
        if self.action.startswith('employee_'):
            person = await EmployeeService(session).get(draft['actor_id'], draft['target'], private=True)
            context = f'{person.last_name} {person.first_name}'
        elif self.action == 'wish_delete':
            item = await WishlistService(session).get(draft['actor_id'], draft['target'], private=True)
            context = item['title']
        elif self.action == 'event_cancel':
            from app.services.calendar import CalendarService
            from app.dates import format_date
            event, _ = await CalendarService(session).inspect(draft['actor_id'], draft['target'], private=True)
            context = f'{event.title} · {format_date(event.starts_on)}'
        elif self.action.startswith('collection_'):
            report = await CollectionService(session).report(draft['actor_id'], draft['target'], private=True)
            context = f'{report["title"]} · учтено {report["total"]:.2f} {report["currency"]}'
        return (context + '\n' if context else '') + labels[self.action]

    async def save(self, session, actor_id, draft):
        target = draft['target']
        if self.action.startswith('employee_'):
            service = EmployeeService(session)
            await service.access_repo.lock_changes()
            person = await service.get(actor_id, target, private=True)
            if person.version != draft['snapshot']:
                raise DialogConflict((f'Карточка изменилась. Сейчас — {person.last_name} {person.first_name}. '
                                      f'Статус — {"активен" if person.is_active else "архив"}.',
                                      card_keyboard(person, (await service.access.require(actor_id, private=True)).role)))
            person = await service.set_active(actor_id, target, self.action == 'employee_restore', private=True)
            actor = await service.access.require(actor_id, private=True)
            return ('Сотрудник восстановлен.' if self.action == 'employee_restore' else 'Сотрудник архивирован.'), card_keyboard(person, actor.role)
        if self.action == 'wish_delete':
            service = WishlistService(session)
            actor = await service._authorize(actor_id, True, True)
            current, _ = await service._item(actor, target, write=True)
            if current.updated_at.isoformat() != draft['snapshot']:
                raise DialogConflict(('Пожелание изменилось. Откройте актуальную карточку.',
                                      InlineKeyboardMarkup(inline_keyboard=[[button('Открыть', f'wish:card:{target}')]])))
            item = await service.get(actor_id, target, private=True)
            await WishlistService(session).delete(actor_id, target, private=True)
            route = f'wish:list:{item["employee_id"]}:0'
        elif self.action == 'event_cancel':
            from app.services.calendar import CalendarService
            service = CalendarService(session)
            await service.reminders.access_repo.lock_changes()
            from app.dialogs.events import EventEditForm
            current, _ = await EventEditForm().initial(session, actor_id, True, target)
            if current != draft['snapshot']:
                raise DialogConflict(('Событие изменилось. Откройте актуальную карточку.',
                                      InlineKeyboardMarkup(inline_keyboard=[[button('Открыть', f'ux:event:{target}:0')]])))
            await service.cancel(actor_id, target, private=True)
            route = 'ux:events::0'
        elif self.action == 'invitation_revoke':
            await AccessService(AccessRepository(session)).revoke_invitation(actor_id, target, private=True)
            route = 'menu:access'
        else:
            service = CollectionService(session)
            if self.action == 'collection_remind':
                await service.remind(actor_id, target, f'dialog:{draft["run"]}', private=True)
            elif self.action in ('collection_join', 'collection_optout'):
                await service.participation(actor_id, target, self.action == 'collection_join', private=True)
            else:
                await service.transition(actor_id, target, 'closed' if self.action == 'collection_close' else 'archived', private=True)
            route = f'collect:card:{target}'
        results = {
            'wish_delete': 'Пожелание удалено.',
            'collection_join': 'Ваш выбор сохранён.',
            'collection_optout': 'Ваш выбор сохранён.',
            'collection_close': 'Состояние сбора обновлено.',
            'collection_archive': 'Состояние сбора обновлено.',
        }
        text = results.get(self.action, 'Действие выполнено.')
        return text, InlineKeyboardMarkup(inline_keyboard=[[button('Открыть', route)]])
