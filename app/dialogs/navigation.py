from datetime import datetime
from zoneinfo import ZoneInfo

from aiogram.filters.callback_data import CallbackData
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import InlineKeyboardMarkup, Message

from app.dates import format_date
from app.dialogs.core import button, respond
from app.models import Role
from app.repositories.access import AccessRepository
from app.services.access import AccessService, AccessDenied, SectionUnavailable, InvalidAction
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


def markup(rows, *, home=True):
    return InlineKeyboardMarkup(inline_keyboard=[*rows, *([[button('Главное меню', 'menu:home')]] if home else [])])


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
                limit = 2**63 if screen in {'assign', 'assign_on', 'assign_off'} else 2**31
                if screen in {'assign', 'assign_on', 'assign_off', 'employee_more', 'event'}:
                    if not 0 < int(value) < limit:
                        raise InvalidAction
                if screen not in {'profile', 'birthdays_public'} and actor.role not in STAFF:
                    raise AccessDenied
                text, rows = 'Выберите действие.', []
                draft = {'choice_page': page, 'query': query}
                if screen == 'profile':
                    from app.services.profiles import ProfileService
                    from app.dialogs.profiles import profile_text, profile_keyboard
                    person = await ProfileService(session).get(actor_id, private=private)
                    settings = await ReminderService(session).repo.settings()
                    text = profile_text(person, leap_policy=settings.leap_policy)
                    rows = profile_keyboard(actor.role).inline_keyboard if person else [[nav('Заполнить', 'form', 'profile')],
                                                                             [button('Назад', 'menu:home')]]
                elif screen == 'employee_more':
                    person = await EmployeeService(session).get(actor_id, int(value), private=private)
                    text = f'{person.first_name} {person.last_name}'
                    for label, item in [('Отдел', person.department), ('Должность', person.position),
                                        ('Комментарий', person.comment),
                                        ('Дата приёма', format_date(person.hired_on) if person.hired_on else None)]:
                        if item:
                            text += f'\n{label}: {item}'
                    rows = [[button('Редактировать', f'emp:edit:{person.id}')],
                            [button('Назад', f'emp:card:{person.id}')]]
                elif screen == 'access':
                    await AccessService(AccessRepository(session)).require(actor_id, private=private, roles={Role.ADMIN})
                    text = 'Управление доступом'
                    rows = [[nav('Создать приглашение', 'form', 'invite')], [nav('Пользователи', 'users')],
                            [nav('Приглашения', 'invitations')]]
                elif screen == 'users':
                    choices = await selections.users(session, actor_id, draft)
                    text = 'Пользователи' + (f' · страница {page + 1}' if page else '')
                    rows = [[nav(label, 'account', key)] for key, label in choices]
                    self.pages(rows, screen, value, page, len(choices))
                elif screen == 'invitations':
                    await AccessService(AccessRepository(session)).require(actor_id, private=private, roles={Role.ADMIN})
                    invitations = await DialogChoiceService(session).invitations(actor_id, private=private, page=page)
                    text = 'Приглашения' + (f' · страница {page + 1}' if page else '')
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
                    text = f'Сотрудники: {total}. Поиск — напиши имя или фамилию.' + (f' Страница {page + 1}.' if page else '')
                    rows = [[button(f'{p.last_name} {p.first_name}' + (f' · №{p.id}' if sum(x.last_name == p.last_name and x.first_name == p.first_name for x in people) > 1 else ''), f'emp:card:{p.id}')] for p in people]
                    rows += [[nav('Активные', 'employees', 'active'), nav('Архив', 'employees', 'archived')],
                             [button('Добавить', 'emp:add')]]
                    if actor.role == Role.ADMIN:
                        rows.append([nav('Пригласить', 'form', 'invite')])
                    self.pages(rows, screen, status, page, len(people))
                elif screen == 'wishlists':
                    choices = await WishlistService(session).directory(actor_id, private=private, query=query, page=page)
                    text = 'Пожелания сотрудников. Поиск — напиши имя или фамилию.' + (f' Страница {page + 1}.' if page else '')
                    rows = [[button(p['name'], f'wish:list:{p["id"]}:0')] for p in choices]
                    rows.append([button('Мой вишлист', 'wish:own')])
                    self.pages(rows, screen, value, page, len(choices))
                elif screen == 'events':
                    choices = await selections.events(session, actor_id, draft)
                    text = 'События. Поиск — напиши название.' + (f' Страница {page + 1}.' if page else '')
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
                elif screen == 'birthdays_public':
                    if value:
                        raise InvalidAction
                    from app.services.birthdays import BirthdayDirectory
                    result = await BirthdayDirectory(session).view(actor_id, private=private, page=page)
                    text = 'Все дни рождения' + ''.join(
                        f'\n{p["birth_day"]:02d}.{p["birth_month"]:02d} — {p["first_name"]} {p["last_name"]}'
                        for p in result['items'])
                    if not result['items']:
                        text += '\nПока нет дней рождения.'
                    controls = []
                    if page:
                        controls.append(nav('Предыдущая страница', screen, '', page - 1))
                    if result['has_more']:
                        controls.append(nav('Следующая страница', screen, '', page + 1))
                    if controls:
                        rows.append(controls)
                elif screen == 'birthdays_year':
                    settings = await ReminderService(session).repo.settings()
                    today = (await AccessRepository(session).now()).astimezone(ZoneInfo(settings.timezone)).date()
                    if value:
                        raise InvalidAction
                    _, _, total, entries = await CalendarService(session).view(
                        actor_id, private=private, mode='all', day=today, kind='birthdays', page=page + 1)
                    text = 'Все дни рождения' + ''.join(f'\n{entry.day:%d.%m} — {entry.title}' for entry in entries)
                    if not entries:
                        text += '\nПока нет дней рождения.'
                    rows = [[button(entry.title, f'emp:card:{entry.employee_id}')] for entry in entries]
                    rows += [[nav('Месяц', 'birthdays'), nav('Ближайшие', 'upcoming', f'{today:%Y%m%d}_birthdays')], [nav('Сводка', 'summary')]]
                    controls = []
                    if page:
                        controls.append(nav('Предыдущая страница', screen, '', page - 1))
                    from app.services.birthdays import PAGE_SIZE
                    if total > (page + 1) * PAGE_SIZE:
                        controls.append(nav('Следующая страница', screen, '', page + 1))
                    if controls:
                        rows.append(controls)
                elif screen in ('calendar', 'birthdays', 'summary', 'day', 'upcoming'):
                    text, rows = await self.calendar(session, actor_id, private, screen, value, page)
                elif screen == 'notify':
                    recipient = await ReminderService(session).personal(actor_id, private=private)
                    text = f'Личные уведомления — {"включены" if recipient.enabled else "выключены"}.'
                    rows = [[nav('Изменить настройки', 'form', 'personal')]]
                    if actor.role == Role.ADMIN:
                        rows.append([nav('Общие настройки', 'settings')])
                elif screen == 'settings':
                    text = 'Настройки'
                    recipient = await ReminderService(session).repo.recipient(actor_id)
                    if recipient and recipient.authorized:
                        rows.append([nav('Мои уведомления', 'notify')])
                    if actor.employee_id:
                        rows.append([nav('Мой профиль', 'profile'), button('Мои пожелания', 'wish:own')])
                    if actor.role == Role.MANAGER:
                        rows.append([nav('Импорт Excel', 'excel')])
                    if actor.role == Role.ADMIN:
                        rows += [[nav('Рассылка', 'broadcast_help')],
                                 [nav('Время и календарь', 'notification_settings')],
                                 [nav('Получатели', 'recipients'), nav('Доступ', 'access')],
                                 [nav('Excel', 'excel'), nav('Журнал', 'journal')], [nav('Аудит', 'audit')]]
                elif screen == 'broadcast_help':
                    await AccessService(AccessRepository(session)).require(actor_id, private=private, roles={Role.ADMIN})
                    text = 'Открой приложение BirthdAI → Настройки → Рассылка. Выбери получателей, проверь текст и подтверди отправку.'
                    rows = [[nav('Назад', 'settings')]]
                elif screen == 'notification_settings':
                    await ReminderService(session).authorize(actor_id, private, admin=True)
                    text = 'Уведомления'
                    rows = [[nav('Время и 29 февраля', 'form', 'settings')],
                            [nav('Выходные', 'form', 'workday'), nav('Рабочий календарь', 'workdays')],
                            [nav('Назад', 'settings')]]
                elif screen == 'recipients':
                    await ReminderService(session).authorize(actor_id, private, admin=True)
                    choices = await DialogChoiceService(session).users(actor_id, private=private, staff=True, page=page)
                    text = 'Получатели: выбери руководителя, который уже открыл бота.'
                    for key, label in choices:
                        user = await AccessRepository(session).user(int(key))
                        if user.started_at is not None:
                            row = await ReminderService(session).repo.recipient(int(key))
                            text_label = ('✓ ' if row and row.authorized and row.enabled else '') + label
                            rows.append([nav(text_label, 'assign', key)])
                    self.pages(rows, screen, value, page, len(choices))
                    rows.append([nav('Назад', 'settings')])
                elif screen == 'assign':
                    await ReminderService(session).authorize(actor_id, private, admin=True)
                    user = await AccessRepository(session).user(int(value))
                    if user is None or user.role not in STAFF or not user.is_active or user.started_at is None:
                        raise AccessDenied
                    recipient = await ReminderService(session).repo.recipient(int(value))
                    text = 'Назначить получателем личных уведомлений?'
                    rows = [[nav('Включить', 'assign_on', value), nav('Отключить', 'assign_off', value)],
                            [nav('Назад', 'recipients')]]
                elif screen in ('assign_on', 'assign_off'):
                    await ReminderService(session).assign(actor_id, int(value), screen == 'assign_on', private=private)
                    text = 'Сохранено.'
                    rows = [[nav('Получатели', 'recipients')]]
                elif screen == 'journal':
                    entries = await ReminderService(session).journal(actor_id, private=private, page=page)
                    text = 'Журнал отправок'
                    statuses = {'pending': 'ожидает', 'sending': 'отправляется', 'retry': 'повтор',
                                'sent': 'отправлено', 'skipped': 'пропущено', 'failed': 'ошибка'}
                    for row in entries:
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
                                 [nav('Экспорт календаря', 'form', 'export_calendar')]]
                elif screen in ('collections', 'reports'):
                    raise SectionUnavailable
                else:
                    raise InvalidAction
            await state.set_state(BrowseStates.active)
            await state.set_data(dict(screen=screen, value=str(value), page=page, query=query))
            if screen == 'profile':
                from aiogram.types import InlineKeyboardMarkup
                await respond(event, text, InlineKeyboardMarkup(inline_keyboard=rows))
            else:
                parent = {'users': 'access', 'invitations': 'access', 'access': 'settings',
                          'excel': 'settings', 'notification_settings': 'settings', 'notify': 'settings',
                          'journal': 'settings', 'audit': 'settings', 'workdays': 'notification_settings',
                          'events': 'calendar', 'summary': 'birthdays', 'day': 'calendar',
                          'upcoming': 'birthdays', 'wishlists': 'employees', 'event': 'events'}.get(screen)
                if not any(b.text == 'Назад' for row in rows for b in row):
                    rows.append([nav('Назад', parent) if parent else button('Назад', 'menu:home')])
                await respond(event, text, markup(rows, home=False))
        except SectionUnavailable:
            await state.clear()
            await respond(event, 'Этот раздел больше недоступен')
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
        rows = []
        for entry in entries:
            if entry.employee_id:
                rows.append([button(entry.title, f'emp:card:{entry.employee_id}')])
            elif entry.event_id:
                rows.append([nav(entry.title, 'event', entry.event_id)])
        rows += [[nav('Предыдущий месяц', screen, f'{previous:%Y%m%d}_{kind}'),
                  nav('Следующий месяц', screen, f'{following:%Y%m%d}_{kind}')],
                 [nav('Текущий месяц', screen), nav('Ближайшие', 'upcoming', f'{today:%Y%m%d}_{kind}')]]
        if screen == 'birthdays' or (screen == 'upcoming' and kind == 'birthdays'):
            rows.append([nav('Все дни рождения', 'birthdays_year'), nav('Сводка', 'summary')])
        else:
            rows += [[nav('Выбрать месяц', 'form', 'month_view'), nav('Выбрать дату', 'form', 'calendar_day')],
                     [nav('События', 'events'), nav('Создать событие', 'form', 'event')]]
        self.pages(rows, screen, key, page, min(5, total - page * 5), size=5)
        return text, rows
