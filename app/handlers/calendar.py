import re
from datetime import datetime

from aiogram import F, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, Message

from app.dates import format_date
from app.handlers.common import execute
from app.keyboards import main_menu
from app.models import User
from app.services.access import InvalidAction
from app.services.calendar import CalendarService, STAFF

HELP = ('/calendar [ММ.ГГГГ или ДД.ММ.ГГГГ] [все|др|события] [страница]\n'
        '/upcoming [все|др|события] [страница] — ближайшие 30 дней\n'
        '/summary ММ.ГГГГ [все|др|события] [страница]')
STAFF_HELP = ('/event_add название=Встреча; дата=10.12.2099; время=15:30; место=Зал; '
              'повтор=год; получатели=личные; дни=7,1,0\n'
              '/event ID — настройки\n/event_edit ID поле=значение\n/event_cancel ID — отменить')
FILTERS = {'все': 'all', 'др': 'birthdays', 'события': 'events'}
FIELDS = {'название': 'title', 'дата': 'starts_on', 'время': 'starts_at', 'место': 'location',
          'повтор': 'annual', 'ответственный': 'responsible', 'получатели': 'recipients', 'дни': 'days'}


def event_fields(raw):
    result = {}
    for part in raw.split(';'):
        key, sep, value = part.partition('=')
        field = FIELDS.get(key.strip().lower())
        value = value.strip()
        if not sep or not field or field in result:
            raise InvalidAction
        if field == 'starts_on':
            value = datetime.strptime(value, '%d.%m.%Y').date()
        elif field == 'starts_at':
            value = datetime.strptime(value, '%H:%M').time() if value else None
        elif field == 'annual':
            if value not in ('год', 'раз'):
                raise InvalidAction
            value = value == 'год'
        elif field == 'responsible':
            value = int(value)
        elif field == 'recipients':
            value = None if value == 'личные' else [int(item) for item in value.split(',')]
        elif field == 'days':
            value = [] if value == '-' else [int(item) for item in value.split(',')]
        elif field == 'location':
            value = value or None
        result[field] = value
    return result


def build_calendar_router(sessions):
    router = Router(name='calendar')

    @router.message(Command('calendar', 'upcoming', 'summary'))
    async def view(message: Message, command: CommandObject):
        async def action(access, actor_id, private):
            args = (command.args or '').split()
            mode = 'month' if command.command == 'calendar' else command.command
            day = None
            if mode != 'upcoming' and args and '.' in args[0]:
                raw = args.pop(0)
                if re.fullmatch(r'\d{2}\.\d{4}', raw):
                    day = datetime.strptime(raw, '%m.%Y').date()
                elif mode == 'month':
                    day = datetime.strptime(raw, '%d.%m.%Y').date()
                    mode = 'day'
                else:
                    raise InvalidAction
            kind = args.pop(0) if args and args[0] in FILTERS else 'все'
            page = int(args.pop(0)) if args else 1
            if args:
                raise InvalidAction
            start, end, total, rows = await CalendarService(access.repo.session).view(
                actor_id, private=private, mode=mode, day=day, kind=FILTERS[kind], page=page)
            heading = 'Сводка' if mode == 'summary' else 'Календарь'
            period = format_date(start) if start == end else f'{format_date(start)} — {format_date(end)}'
            lines = [f'{heading}, {period}. Записей: {total}. Страница {page}.']
            lines.extend(row.line() for row in rows)
            if not rows:
                lines.append('На этой странице записей нет.')
            if total > page * 5:
                period_arg = '' if mode == 'upcoming' else start.strftime(' %d.%m.%Y' if mode == 'day' else ' %m.%Y')
                lines.append(f'Далее: /{command.command}{period_arg} {kind} {page + 1}')
            return '\n'.join(lines), None
        await execute(sessions, message, action)

    @router.message(Command('event', 'event_add', 'event_edit', 'event_cancel'))
    async def manage(message: Message, command: CommandObject):
        async def action(access, actor_id, private):
            service = CalendarService(access.repo.session)
            raw = (command.args or '').strip()
            if command.command == 'event_add':
                identifier = await service.save(actor_id, event_fields(raw), private=private)
            elif command.command == 'event_edit':
                identifier, fields = raw.split(maxsplit=1)
                identifier = await service.save(actor_id, event_fields(fields), identifier=int(identifier), private=private)
            elif command.command == 'event_cancel':
                await service.cancel(actor_id, int(raw), private=private)
                return 'Событие отменено.', None
            else:
                event, audience = await service.inspect(actor_id, int(raw), private=private)
                owner = await access.repo.session.get(User, event.responsible_id)
                recipients = 'личные' if event.all_private else ', '.join(map(str, audience))
                return (f'№{event.id} {event.title}\n{format_date(event.starts_on)}'
                        f' {event.starts_at.strftime("%H:%M") if event.starts_at else ""}\n'
                        f'Место: {event.location or "—"}. Повтор: {"год" if event.annual else "раз"}.\n'
                        f'Ответственный: {owner.telegram_id}. Получатели: {recipients[:2000]}. Дни: {event.days}.', None)
            return f'Событие №{identifier} сохранено.', None
        await execute(sessions, message, action, STAFF)

    @router.callback_query(F.data == 'calendar:menu')
    async def menu(query: CallbackQuery):
        async def action(access, actor_id, private):
            user = await access.require(actor_id, private=private)
            help_text = HELP + ('\n' + STAFF_HELP if user.role in STAFF else '')
            return help_text, main_menu(user.role)
        await execute(sessions, query, action)
    return router
