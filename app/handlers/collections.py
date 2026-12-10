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
    router = Router(name='collections_retired')

    @router.message(Command('collections', 'collection', 'collection_add', 'collection_edit',
                            'collection_pay', 'collection_refund', 'collection_member', 'collection_optout',
                            'collection_join', 'collection_close', 'collection_archive', 'collection_remind',
                            'collection_members', 'collection_history', 'collection_audit'))
    @router.callback_query(F.data.startswith('collect:'))
    async def retired(event):
        async def action(access, actor_id, private):
            from app.services.access import SectionUnavailable
            raise SectionUnavailable
        await execute(sessions, event, action)

    return router
