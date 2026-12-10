from datetime import datetime
from zoneinfo import ZoneInfo

from aiogram.filters.callback_data import CallbackData
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import InlineKeyboardMarkup, Message

from app.dates import format_date
from app.dialogs.core import button, respond
from app.models import Role
from app.repositories.access import AccessRepository
from app.services.access import AccessService, AccessDenied, InvalidAction
from app.services.audit import AuditService
from app.services.dialog_choices import DialogChoiceService
from app.services.calendar import CalendarService
from app.services.collections import CollectionService
from app.services.employees import EmployeeService
from app.services.excel import ExcelService
from app.services.reminders import ReminderService
from app.services.wishlists import WishlistService
from app.dialogs import selections

STAFF = {Role.ADMIN, Role.MANAGER}


class Navigation(CallbackData, prefix='ux'):
    screen: str
    value: str = ''
    page: int = 0


class BrowseStates(StatesGroup):
    active = State()


def nav(text, screen, value='', page=0):
    return button(text, Navigation(screen=screen, value=str(value), page=page).pack())


def markup(rows):
    return InlineKeyboardMarkup(inline_keyboard=[*rows, [button('Главное меню', 'menu:home')]])


class Browser:
    def __init__(self, sessions):
        self.sessions = sessions

    async def show(self, event, state, screen, value='', page=0, query=''):
        message = event.message if hasattr(event, 'message') else event
        private = isinstance(message, Message) and message.chat.type == 'private' and message.chat.id == event.from_user.id
        if type(page) is not int or not 0 <= page <= 10000:
            return await respond(event, 'Страница недоступна.')
        actor_id = event.from_user.id
        try:
            async with self.sessions.begin() as session:
                actor = await AccessService(AccessRepository(session)).require(actor_id, private=private)
                text, rows = 'Выберите действие.', []
                draft = {'choice_page': page, 'query': query}
                if screen == 'access':
                    await AccessService(AccessRepository(session)).require(actor_id, private=private, roles={Role.ADMIN})
                    text = 'Управление доступом'
                    rows = [[nav('Создать приглашение', 'form', 'invite')], [nav('Пользователи', 'users')],
                            [nav('Приглашения', 'invitations')]]
                elif screen == 'users':
                    choices = await selections.users(session, actor_id, draft)
                    text = f'Пользователи. Страница {page + 1}.'
                    rows = [[nav(label, 'account', key)] for key, label in choices]
                    self.pages(rows, screen, value, page, len(choices))
                elif screen == 'invitations':
                    await AccessService(AccessRepository(session)).require(actor_id, private=private, roles={Role.ADMIN})
                    invitations = await DialogChoiceService(session).invitations(actor_id, private=private, page=page)
                    text = f'Приглашения. Страница {page + 1}.'
                    roles = {Role.ADMIN: 'администратор', Role.MANAGER: 'менеджер', Role.EMPLOYEE: 'сотрудник'}
                    for row in invitations:
                        text += f'\n№{row["id"]} · {roles[row["role"]]} · {row["status"]}'
                        if row['status'] == 'активно':
                            rows.append([nav(f'Отозвать №{row["id"]}', 'revoke', row['id'])])
                    self.pages(rows, screen, value, page, len(invitations))
                    rows.append([nav('Создать приглашение', 'form', 'invite')])
                elif screen == 'employees':
                    status = value if value in ('active', 'archived', 'all') else 'active'
                    people, total = await EmployeeService(session).search(actor_id, private=private, status=status, page=page, query=query)
                    text = f'Сотрудники. Страница {page + 1}. Всего: {total}.\nДля поиска отправьте фамилию или имя.'
                    rows = [[button(f'{p.last_name} {p.first_name} · №{p.id}', f'emp:card:{p.id}')] for p in people]
                    rows += [[nav('Активные', 'employees', 'active'), nav('Архив', 'employees', 'archived')],
                             [button('Добавить сотрудника', 'emp:add')]]
                    self.pages(rows, screen, status, page, len(people))
                elif screen == 'wishlists':
                    choices = await WishlistService(session).directory(actor_id, private=private, query=query, page=page)
                    text = f'Вишлисты коллег. Страница {page + 1}.\nДля поиска отправьте имя или фамилию.'
                    rows = [[button(p['name'], f'wish:list:{p["id"]}:0')] for p in choices]
                    rows.append([button('Мой вишлист', 'wish:own')])
                    self.pages(rows, screen, value, page, len(choices))
                elif screen == 'events':
                    choices = await selections.events(session, actor_id, draft)
                    text = f'События. Страница {page + 1}.\nДля поиска отправьте название.'
                    rows = [[nav(label, 'event', key)] for key, label in choices]
                    rows.append([nav('Создать событие', 'form', 'event')])
                    self.pages(rows, screen, value, page, len(choices))
                elif screen == 'event':
                    event_row, audience = await CalendarService(session).inspect(actor_id, int(value), private=private)
                    text = (f'{event_row.title}\n{format_date(event_row.starts_on)}\n'
                            f'Время — {event_row.starts_at.strftime("%H:%M") if event_row.starts_at else "не задано"}\n'
                            f'Место — {event_row.location or "не задано"}')
                    rows = [[nav('Редактировать', 'event_edit', value), nav('Отменить событие', 'event_cancel', value)],
                            [nav('Список событий', 'events')]]
                elif screen in ('calendar', 'birthdays', 'summary', 'day', 'upcoming'):
                    text, rows = await self.calendar(session, actor_id, private, screen, value, page)
                elif screen == 'notify':
                    recipient = await ReminderService(session).personal(actor_id, private=private)
                    text = f'Личные уведомления — {"включены" if recipient.enabled else "выключены"}.'
                    rows = [[nav('Изменить настройки', 'form', 'personal')]]
                    if actor.role == Role.ADMIN:
                        rows.append([nav('Общие настройки', 'settings')])
                elif screen == 'settings':
                    await ReminderService(session).authorize(actor_id, private, admin=True)
                    text = 'Общие настройки'
                    rows = [[nav('Время, зона и 29 февраля', 'form', 'settings')],
                            [nav('Рабочий календарь', 'form', 'workday'), nav('Даты календаря', 'workdays')],
                            [nav('Группы и получатели', 'recipients'), nav('Подключить группу', 'form', 'group')],
                            [nav('Журнал отправок', 'journal'), nav('Аудит', 'audit')]]
                elif screen in ('journal', 'recipients'):
                    entries = await ReminderService(session).journal(actor_id, private=private, page=page, recipients=screen == 'recipients')
                    text = 'Получатели' if screen == 'recipients' else 'Журнал отправок'
                    for row in entries:
                        if screen == 'recipients':
                            text += f'\n№{row.id} · {"группа" if row.kind == "group" else "личный"} · {"вкл." if row.enabled else "выкл."}'
                            if row.kind == 'group':
                                rows.append([nav(f'Настроить группу №{row.id}', 'group', row.chat_id)])
                        else:
                            statuses = {'pending': 'ожидает', 'sending': 'отправляется', 'retry': 'повтор', 'sent': 'отправлено', 'skipped': 'пропущено', 'failed': 'ошибка'}
                            text += f'\n№{row.id} · {format_date(row.occurrence)} · {statuses[row.status]}'
                    self.pages(rows, screen, value, page, len(entries), size=10)
                elif screen == 'workdays':
                    year = int(value) if value else datetime.now(ZoneInfo('Europe/Minsk')).year
                    entries = await ReminderService(session).workdays(actor_id, year, private=private, page=page)
                    text = f'Рабочий календарь {year}' + ''.join(f'\n{format_date(row.day)} · {"рабочий" if row.is_working else "нерабочий"}' for row in entries)
                    rows = [[nav('Предыдущий год', 'workdays', year - 1), nav('Следующий год', 'workdays', year + 1)],
                            [nav('Изменить дату', 'form', 'workday')]]
                    self.pages(rows, screen, year, page, len(entries), size=20)
                elif screen == 'audit':
                    entries = await AuditService(session).journal(actor_id, private=private, page=page)
                    settings = await ReminderService(session).repo.settings()
                    text = 'Аудит' + ''.join(f'\n№{row["id"]} · {format_date(row["created_at"].astimezone(ZoneInfo(settings.timezone)).date())} · действие учтено' for row in entries)
                    self.pages(rows, screen, value, page, len(entries), size=10)
                elif screen == 'excel':
                    await ExcelService(session).authorize(actor_id, private)
                    text = 'Excel'
                    rows = [[nav('Скачать шаблон', 'template'), nav('Импорт сотрудников', 'upload')]]
                    if actor.role == Role.ADMIN:
                        rows += [[nav('Экспорт сотрудников', 'export', 'employees'), nav('Экспорт событий', 'export', 'events')],
                                 [nav('Экспорт календаря', 'form', 'export_calendar')],
                                 [nav('Экспорт сборов', 'export', 'collections'), nav('Отчёт сбора', 'reports')]]
                elif screen in ('collections', 'reports'):
                    status = value if value in ('open', 'closed', 'archived', 'all') else 'open'
                    entries = await CollectionService(session).list(actor_id, private=private, status=status, page=page)
                    text = f'{"Отчёты" if screen == "reports" else "Сборы"}. Страница {page + 1}.'
                    rows = [[button(row['title'], f'collect:card:{row["id"]}')] for row in entries]
                    rows.append([nav('Активные', screen, 'open'), nav('Закрытые', screen, 'closed'), nav('Архив', screen, 'archived')])
                    if actor.role in STAFF:
                        rows.append([nav('Создать сбор', 'form', 'collection')])
                    self.pages(rows, screen, status, page, len(entries))
                else:
                    raise InvalidAction
            await state.set_state(BrowseStates.active)
            await state.set_data(dict(screen=screen, value=str(value), page=page, query=query))
            await respond(event, text, markup(rows))
        except AccessDenied:
            from app.handlers.common import DENIED
            await state.clear()
            await respond(event, DENIED)
        except (InvalidAction, ValueError, OverflowError):
            await respond(event, 'Действие недоступно. Вернитесь в главное меню.', markup([]))

    def pages(self, rows, screen, value, page, count, size=8):
        buttons = []
        if page:
            buttons.append(nav('Предыдущая страница', screen, value, page - 1))
        if count == size:
            buttons.append(nav('Следующая страница', screen, value, page + 1))
        if buttons:
            rows.append(buttons)

    async def calendar(self, session, actor_id, private, screen, value, page):
        from app.services.reminders import ReminderService
        settings = await ReminderService(session).repo.settings()
        today = (await AccessRepository(session).now()).astimezone(ZoneInfo(settings.timezone)).date()
        if value:
            raw, kind = value.split('_')
            day = datetime.strptime(raw, '%Y%m%d').date()
        else:
            day, kind = (today if screen in ('day', 'upcoming') else today.replace(day=1)), 'birthdays' if screen == 'birthdays' else 'all'
        mode = 'day' if screen == 'day' else 'upcoming' if screen == 'upcoming' else 'month'
        start, end, total, entries = await CalendarService(session).view(
            actor_id, private=private, mode=mode, day=day, kind=kind, page=page + 1)
        calendar = await ReminderService(session).repo.calendar()
        text = f'{format_date(start)} — {format_date(end)}\n'
        text += '\n'.join(entry.line() + (' · нерабочий день' if not calendar.get(entry.day, entry.day.weekday() < 5) else '') for entry in entries) or 'Событий нет.'
        from datetime import timedelta
        previous = (start - timedelta(days=1)).replace(day=1)
        following = (end + timedelta(days=1)).replace(day=1)
        key = f'{start:%Y%m%d}_{kind}'
        rows = [[nav('Предыдущий месяц', screen, f'{previous:%Y%m%d}_{kind}'), nav('Следующий месяц', screen, f'{following:%Y%m%d}_{kind}')],
                [nav('Текущий месяц', screen), nav('Выбрать дату', 'form', 'calendar_day')],
                [nav('Все', screen, f'{start:%Y%m%d}_all'), nav('ДР', screen, f'{start:%Y%m%d}_birthdays'),
                 nav('События', screen, f'{start:%Y%m%d}_events')]]
        rows.append([nav('Сегодня', 'day', f'{today:%Y%m%d}_{kind}'),
                     nav('Ближайшие ДР', 'upcoming', f'{today:%Y%m%d}_birthdays'),
                     nav('Выбрать месяц', 'form', 'month_view')])
        self.pages(rows, screen, key, page, min(5, total - page * 5), size=5)
        return text, rows
