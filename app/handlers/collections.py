import re
from datetime import date, datetime
from zoneinfo import ZoneInfo

from aiogram import F, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from app.dates import format_date
from app.handlers.common import execute
from app.keyboards import main_menu
from app.models import Role
from app.services.access import AccessDenied, InvalidAction
from app.services.audit import AuditService
from app.services.collections import CollectionService, STAFF
from app.services.reminders import ReminderService


HELP = (
    'Сборы — только учёт, без платежей. Участие добровольное.\n'
    '/collections [open|closed|archived|all] [страница]\n'
    '/collection ID — итоги и собственный взнос\n'
    '/collection_history ID [страница] — доступная история\n'
    '/collection_optout ID — отказаться\n/collection_join ID — вернуться\n'
    'Администратору/менеджеру:\n'
    '/collection_add название=Подарок; срок=20.12.2099; именинник=7; взнос=25.00; цель=100.00\n'
    '/collection_edit ID подарок=90.00; ответственный=Telegram_ID\n'
    '/collection_pay ID ID_сотрудника сумма\n/collection_refund ID ID_сотрудника сумма\n'
    '/collection_member ID ID_сотрудника on|off\n'
    '/collection_remind ID\n/collection_close ID\n/collection_archive ID\n'
    'Ответственному: /collection_members ID и /collection_audit ID [страница].'
)
STATUS = {'open': 'открыт', 'closed': 'закрыт', 'archived': 'архив'}
ENTITIES = {'employee': 'сотрудник', 'user': 'пользователь', 'invitation': 'приглашение',
            'wishlist': 'вишлист', 'event': 'событие',
            'recipient': 'получатель', 'reminders': 'уведомления', 'calendar': 'календарь',
            'collection': 'сбор', 'participant': 'участник', 'contribution': 'взнос'}
ACTIONS = {'cancelled': 'отменено', 'created': 'создано', 'updated': 'изменено', 'deleted': 'удалено', 'restored': 'восстановлено',
           'archived': 'архивировано', 'closed': 'закрыто', 'payment': 'взнос учтён', 'refund': 'возврат учтён',
           'included': 'включён', 'excluded': 'исключён', 'joined': 'участвует', 'opted_out': 'добровольный отказ',
           'responsible_reassigned': 'ответственный заменён', 'manual_reminder': 'напоминание запрошено',
           'revoked': 'отозвано', 'redeemed': 'приглашение принято', 'access_changed': 'права изменены',
           'preferences_changed': 'настройки изменены', 'group_changed': 'разрешение группы изменено',
           'configured': 'настроено', 'changed': 'изменено', 'started': 'личные уведомления подключены',
           'bootstrapped': 'администратор создан при запуске'}


def audit_details(details, currency):
    if 'amount' in details:
        return f'Сумма: {details["amount"]} {currency}'
    names = {'title': 'Название', 'deadline': 'Срок', 'target': 'Цель', 'fixed_amount': 'Взнос', 'gift_cost': 'Расходы'}
    def value(key, text):
        if text == 'None':
            return '—'
        return format_date(date.fromisoformat(text)) if key == 'deadline' else text
    lines = []
    for key, after in details.get('after', {}).items():
        before = details.get('before', {}).get(key)
        if before != after:
            lines.append(f'{names[key]}: {value(key, before)} → {value(key, after)}')
    return '; '.join(lines)[:220]


def fields(text):
    names = {'название': 'title', 'срок': 'deadline', 'взнос': 'fixed_amount', 'цель': 'target',
             'подарок': 'gift_cost', 'ответственный': 'responsible_telegram_id',
             'именинник': 'beneficiary_id', 'событие': 'event_id', 'валюта': 'currency'}
    values = {}
    for part in text.split(';'):
        key, separator, value = part.strip().partition('=')
        key, value = key.strip().lower(), value.strip()
        if not separator or key not in names or names[key] in values:
            raise InvalidAction
        field = names[key]
        if field == 'deadline':
            if not re.fullmatch(r'\d{2}\.\d{2}\.\d{4}', value):
                raise InvalidAction
            value = datetime.strptime(value, '%d.%m.%Y').date()
        elif field in {'beneficiary_id', 'responsible_telegram_id', 'event_id'}:
            value = int(value) if value else None
        else:
            value = value or None
        values[field] = value
    return values


def button(label, data):
    return InlineKeyboardButton(text=label, callback_data=data)


def card_text(report):
    currency = report['currency']
    amount = lambda value: f'{value:.2f} {currency}' if value is not None else 'не задана'
    lines = [f'Сбор №{report["id"]}: {report["title"]}', f'Статус: {STATUS[report["status"]]}.',
             f'Срок: {format_date(report["deadline"])}.', f'Учтено: {amount(report["total"])}.',
             f'Цель: {amount(report["target"])}. До цели: {amount(report["remaining"])}.',
             f'Подарок/расходы: {amount(report["gift_cost"])}. Остаток: {amount(report["balance"])}.',
             f'Предложенный взнос: {amount(report["fixed_amount"]) if report["fixed_amount"] is not None else "произвольный"}.']
    if report['is_responsible']:
        lines.append('Вы — ответственный за сбор.')
    if report['own']:
        own = report['own']
        lines.append(f'Ваш взнос: {amount(own["paid"])}. До предложенного: {amount(own["remaining"])}.')
        if own['opted_out'] or not own['included']:
            lines.append('Вы не участвуете в напоминаниях этого сбора.')
    lines.append('Участие добровольное. Бот не принимает платежи.')
    return '\n'.join(lines)


def build_collection_router(sessions):
    router = Router(name='collections')

    async def listing(access, actor_id, private, status='open', page=0):
        service = CollectionService(access.repo.session)
        rows = await service.list(actor_id, private=private, status=status, page=page)
        text = f'Сборы, страница {page + 1}.\n' + '\n'.join(
            f'№{row["id"]}: {row["title"]}, до {format_date(row["deadline"])}' for row in rows)
        if not rows:
            text += 'Доступных сборов нет.'
        buttons = [[button(f'№{row["id"]} {row["title"]}'[:60], f'collect:card:{row["id"]}')] for row in rows]
        navigation = []
        if page:
            navigation.append(button('Назад', f'collect:list:{status}:{page-1}'))
        if len(rows) == 8:
            navigation.append(button('Далее', f'collect:list:{status}:{page+1}'))
        if navigation:
            buttons.append(navigation)
        buttons.append([button('Как работать со сборами', 'collect:help')])
        return text, InlineKeyboardMarkup(inline_keyboard=buttons)

    async def card(access, actor_id, private, collection_id):
        report = await CollectionService(access.repo.session).report(actor_id, collection_id, private=private)
        actor = await access.require(actor_id, private=private)
        buttons = []
        if report['status'] == 'open':
            if report['own']:
                action, label = ('join', 'Участвовать') if report['own']['opted_out'] else ('optout', 'Отказаться от участия')
                buttons.append([button(label, f'collect:{action}:{collection_id}')])
            if actor.role in STAFF:
                buttons.append([button('Закрыть сбор', f'collect:close:{collection_id}')])
        elif report['status'] == 'closed' and actor.role in STAFF:
            buttons.append([button('В архив', f'collect:archive:{collection_id}')])
        if actor.role in STAFF and report['status'] != 'archived':
            buttons.append([button('Редактировать', f'ux:collection_edit:{collection_id}:0')])
            if report['status'] == 'open':
                buttons.append([button('Участие сотрудников', f'ux:members:{collection_id}:0')])
                buttons.append([button('Напомнить участникам', f'ux:remind:{collection_id}:0')])
        if actor.role in STAFF and not report['is_responsible'] and report['status'] != 'archived':
            buttons.append([button('Учесть известную операцию', f'ux:known_money:{collection_id}:0')])
        if report['is_responsible']:
            if report['status'] != 'archived':
                buttons.append([button('Учесть взнос / возврат', f'ux:money:{collection_id}:0')])
            buttons.append([button('Участники', f'ux:participants:{collection_id}:0'),
                            button('Аудит сбора', f'ux:collection_audit:{collection_id}:0')])
        if report['is_responsible'] or report['own']:
            buttons.append([button('История операций', f'ux:history:{collection_id}:0')])
        if actor.role == Role.ADMIN:
            buttons.append([button('Скачать отчёт', f'ux:export_report:{collection_id}:0')])
        if actor.role in STAFF:
            buttons.append([button('Создать сбор', 'ux:form:collection:0')])
        buttons.append([button('Список сборов', 'collect:list:open:0')])
        return card_text(report), InlineKeyboardMarkup(inline_keyboard=buttons)

    @router.message(Command('collections', 'collection', 'collection_add', 'collection_edit',
                            'collection_pay', 'collection_refund', 'collection_member', 'collection_optout',
                            'collection_join', 'collection_close', 'collection_archive', 'collection_remind',
                            'collection_members', 'collection_history', 'collection_audit', 'audit'))
    async def command(message: Message, command: CommandObject):
        async def action(access, actor_id, private):
            service = CollectionService(access.repo.session)
            name, args = command.command, (command.args or '').split()
            actor = await access.require(actor_id, private=private)
            if name in {'collection_add', 'collection_edit', 'collection_pay', 'collection_refund',
                        'collection_member', 'collection_close', 'collection_archive', 'collection_remind'}:
                await access.require(actor_id, private=private, roles=STAFF)
            if name == 'collections':
                if len(args) > 2:
                    raise InvalidAction
                return await listing(access, actor_id, private, args[0] if args else 'open', int(args[1])-1 if len(args) == 2 else 0)
            if name == 'collection_add':
                if not command.args:
                    return HELP, main_menu(actor.role)
                data = fields(command.args)
                collection_id = await service.create(actor_id, data, private=private,
                    event_id=data.pop('event_id', None), beneficiary_id=data.pop('beneficiary_id', None), currency=data.pop('currency', 'BYN'))
                return f'Сбор №{collection_id} создан. /collection {collection_id}', None
            if name == 'collection_edit':
                identifier, separator, text = (command.args or '').partition(' ')
                if not separator:
                    raise InvalidAction
                await service.update(actor_id, int(identifier), fields(text), private=private)
                return 'Сбор обновлён.', None
            if name == 'audit':
                if len(args) > 1:
                    raise InvalidAction
                rows = await AuditService(access.repo.session).journal(actor_id, private=private,
                                                                      page=int(args[0])-1 if args else 0)
                settings = await ReminderService(access.repo.session).calendar_config(actor_id, private=private)
                lines = ['Аудит (без индивидуальных сумм):']
                for row in rows:
                    instant = row['created_at'].astimezone(ZoneInfo(settings.timezone))
                    identifier = format_date(date.fromisoformat(row['entity_id'])) if row['entity'] == 'calendar' else row['entity_id']
                    lines.append(f'№{row["id"]} {format_date(instant.date())} {instant:%H:%M}: '
                                 f'{ENTITIES.get(row["entity"], "запись")} {identifier}, '
                                 f'{ACTIONS.get(row["action"], "действие учтено")}, '
                                 f'автор: {row["actor_id"] or "система"}')
                return '\n'.join(lines), main_menu(actor.role)
            if not args:
                raise InvalidAction
            collection_id = int(args[0])
            if name == 'collection' and len(args) == 1:
                return await card(access, actor_id, private, collection_id)
            if name in {'collection_pay', 'collection_refund'} and len(args) == 3:
                await service.record(actor_id, collection_id, int(args[1]), args[2],
                    'payment' if name == 'collection_pay' else 'refund',
                    f'telegram:{actor_id}:{message.message_id}:{name}', private=private)
                return 'Операция учтена.', None
            if name == 'collection_member' and len(args) == 3:
                if args[2] not in {'on', 'off'}:
                    raise InvalidAction
                await service.set_member(actor_id, collection_id, int(args[1]), args[2] == 'on', private=private)
                return 'Участие обновлено. Добровольный отказ сотрудника сохраняется.', None
            if name in {'collection_optout', 'collection_join'} and len(args) == 1:
                await service.participation(actor_id, collection_id, name == 'collection_join', private=private)
                return 'Ваш выбор сохранён.', None
            if name in {'collection_close', 'collection_archive'} and len(args) == 1:
                await service.transition(actor_id, collection_id, 'closed' if name == 'collection_close' else 'archived', private=private)
                return 'Состояние сбора обновлено.', None
            if name == 'collection_remind' and len(args) == 1:
                await service.remind(actor_id, collection_id, f'telegram:{actor_id}:{message.message_id}', private=private)
                return 'Личные напоминания запланированы для подходящих участников.', None
            if name in {'collection_members', 'collection_history', 'collection_audit'} and len(args) <= 2:
                page = int(args[1])-1 if len(args) == 2 else 0
                report = await service.report(actor_id, collection_id, private=private)
                if name == 'collection_members':
                    rows = await service.participants(actor_id, collection_id, private=private, page=page)
                    text = '\n'.join(['Участники (только ответственному):'] + [
                        f'№{row["employee_id"]} {row["name"]}: {row["paid"]:.2f} {report["currency"]}, '
                        f'{"участвует" if row["included"] and not row["opted_out"] and row["active"] else "не участвует"}' for row in rows])
                else:
                    rows = await service.history(actor_id, collection_id, private=private, page=page,
                                                  audit_only=name == 'collection_audit')
                    settings = await ReminderService(access.repo.session).calendar_config(actor_id, private=private)
                    lines = ['История:']
                    for row in rows:
                        instant = row.created_at.astimezone(ZoneInfo(settings.timezone))
                        prefix = f'{format_date(instant.date())} {instant:%H:%M}: '
                        if name == 'collection_audit':
                            lines.append(prefix + f'{ACTIONS.get(row.action, "действие учтено")}, автор №{row.actor_id}. '
                                         + audit_details(row.details, report['currency']))
                        else:
                            lines.append(prefix + f'{row.amount:.2f} {report["currency"]}, '
                                         f'участник №{row.participant_id}, автор №{row.author_id}')
                    text = '\n'.join(lines)
                if len(rows) == 10:
                    text += f'\nДалее: /{name} {collection_id} {page+2}'
                return text, main_menu(actor.role)
            raise InvalidAction
        await execute(sessions, message, action)

    @router.callback_query(F.data.startswith('collect:'))
    async def callback(query: CallbackQuery):
        async def action(access, actor_id, private):
            args = query.data.split(':')
            if args == ['collect', 'help']:
                return HELP, main_menu((await access.require(actor_id, private=private)).role)
            if len(args) == 4 and args[1] == 'list':
                return await listing(access, actor_id, private, args[2], int(args[3]))
            if len(args) != 3:
                raise InvalidAction
            collection_id = int(args[2])
            service = CollectionService(access.repo.session)
            if args[1] == 'card':
                return await card(access, actor_id, private, collection_id)
            if args[1] in {'optout', 'join'}:
                await service.participation(actor_id, collection_id, args[1] == 'join', private=private)
                return 'Ваш выбор сохранён.', None
            if args[1] in {'close', 'archive'}:
                await access.require(actor_id, private=private, roles=STAFF)
                await service.transition(actor_id, collection_id, 'closed' if args[1] == 'close' else 'archived', private=private)
                return 'Состояние сбора обновлено.', None
            raise InvalidAction
        await execute(sessions, query, action)

    return router
