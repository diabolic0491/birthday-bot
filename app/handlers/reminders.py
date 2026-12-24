import re
from datetime import datetime
from zoneinfo import ZoneInfo

from aiogram import F, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, Message

from app.dates import format_date
from app.handlers.common import execute
from app.keyboards import main_menu
from app.models import Role
from app.services.access import InvalidAction
from app.services.reminders import ReminderService


HELP = (
    'Уведомления о днях рождения:\n'
    '/notifications — мои настройки (сначала /start)\n'
    '/notifications on|off [7,3,1,0 или -] [on|off для рабочего дня]\n'
    'По умолчанию: за 7, 3, 1 день и в день рождения, дополнительное напоминание '
    'в последний рабочий день перед выходным/праздником.\n'
    'Администратору:\n'
    '/notify_config [Europe/Minsk 09:00 feb28|mar1]\n'
    '/notify_group CHAT_ID on|off [7,3,1,0] [on|off для рабочего дня]\n'
    '/notify_recipients [страница]\n'
    '/workday ДД.ММ.ГГГГ work|off|reset\n'
    '/workdays [год] [страница]\n'
    '/notification_log [страница]'
)


def toggle(text):
    if text not in {'on', 'off'}:
        raise InvalidAction
    return text == 'on'


def preferences(args):
    if not 1 <= len(args) <= 3:
        raise InvalidAction
    days = [7, 3, 1, 0] if len(args) < 2 else ([] if args[1] == '-' else [int(day) for day in args[1].split(',')])
    return toggle(args[0]), days, toggle(args[2]) if len(args) == 3 else True


def personal_text(recipient):
    return (f'Личные уведомления: {"включены" if recipient.enabled else "выключены"}.\n'
            f'Дней до рождения: {", ".join(map(str, recipient.days)) or "нет"}.\n'
            f'Последний рабочий день: {"да" if recipient.extra_workday else "нет"}.\n'
            '/notifications on 7,3,1,0 on — изменить\n/notifications off — отключить')


def build_reminder_router(sessions):
    router = Router(name='reminders')

    @router.message(Command('notifications'))
    async def personal(message: Message, command: CommandObject):
        async def action(access, actor_id, private):
            service = ReminderService(access.repo.session)
            args = (command.args or '').split()
            if args:
                enabled, days, extra = preferences(args)
                recipient = await service.personal(actor_id, private=private, enabled=enabled, days=days, extra=extra)
            else:
                recipient = await service.personal(actor_id, private=private)
            return personal_text(recipient), main_menu((await access.require(actor_id, private=private)).role)
        await execute(sessions, message, action)

    @router.message(Command('notify_config', 'notify_group', 'workday', 'workdays',
                            'notification_log', 'notify_recipients'))
    async def admin(message: Message, command: CommandObject):
        async def action(access, actor_id, private):
            service = ReminderService(access.repo.session)
            args = (command.args or '').split()
            if command.command == 'notify_config':
                if args and (len(args) != 3 or not re.fullmatch(r'\d{2}:\d{2}', args[1])):
                    raise InvalidAction
                kwargs = dict(timezone=args[0], hour=int(args[1][:2]), minute=int(args[1][3:]), policy=args[2]) if args else {}
                settings = await service.configure(actor_id, private=private, **kwargs)
                text = (f'Время уведомлений: {settings.send_hour:02}:{settings.send_minute:02}, '
                        f'{settings.timezone}. 29 февраля: '
                        f'{"28 февраля" if settings.leap_policy == "feb28" else "1 марта"}.')
            elif command.command == 'notify_group':
                if not 2 <= len(args) <= 4:
                    raise InvalidAction
                enabled, days, extra = preferences(args[1:])
                await service.group(actor_id, int(args[0]), enabled, days, extra, private=private)
                text = 'Настройки разрешённого группового чата сохранены.'
            elif command.command == 'workday':
                if len(args) != 2 or not re.fullmatch(r'\d{2}\.\d{2}\.\d{4}', args[0]) or args[1] not in {'work', 'off', 'reset'}:
                    raise InvalidAction
                day = datetime.strptime(args[0], '%d.%m.%Y').date()
                await service.workday(actor_id, day, {'work': True, 'off': False, 'reset': None}[args[1]], private=private)
                text = f'{format_date(day)}: календарь обновлён.'
            elif command.command == 'workdays':
                if len(args) > 2:
                    raise InvalidAction
                year = int(args[0]) if args else datetime.now(ZoneInfo('Europe/Minsk')).year
                page = int(args[1]) - 1 if len(args) == 2 else 0
                rows = await service.workdays(actor_id, year, private=private, page=page)
                text = '\n'.join([f'Ручной календарь, {year}, страница {page + 1}.'] + [
                    f'{format_date(row.day)}: {"рабочий" if row.is_working else "выходной"}' for row in rows
                ] + ([f'Далее: /workdays {year} {page + 2}'] if len(rows) == 20 else []))
            else:
                if len(args) > 1:
                    raise InvalidAction
                page = int(args[0]) - 1 if args else 0
                recipients = command.command == 'notify_recipients'
                rows = await service.journal(actor_id, private=private, page=page, recipients=recipients)
                lines = [f'{"Получатели" if recipients else "Журнал отправок"}, страница {page + 1}.']
                statuses = {'pending': 'ожидает', 'sending': 'отправляется', 'retry': 'повтор',
                            'sent': 'отправлено', 'skipped': 'пропущено', 'failed': 'ошибка'}
                for row in rows:
                    if recipients:
                        lines.append(f'№{row.id}, чат {row.chat_id}: {"включён" if row.enabled else "выключен"}, '
                                     f'дни {row.days}, рабочий день: {"да" if row.extra_workday else "нет"}')
                    else:
                        lines.append(f'№{row.id}, сотрудник №{row.employee_id or "удалён"}, '
                                     f'{format_date(row.occurrence)}, получатель №{row.recipient_id}: '
                                     f'{statuses[row.status]}, попыток {row.attempts}'
                                     f'{", возможен повтор" if row.uncertain else ""}')
                if len(rows) == 10:
                    lines.append(f'Далее: /{command.command} {page + 2}')
                text = '\n'.join(lines)
            return text, main_menu(Role.ADMIN)
        await execute(sessions, message, action, {Role.ADMIN})

    @router.callback_query(F.data == 'notify:menu')
    async def menu(query: CallbackQuery):
        async def action(access, actor_id, private):
            user = await access.require(actor_id, private=private)
            return HELP, main_menu(user.role)
        await execute(sessions, query, action)

    return router
