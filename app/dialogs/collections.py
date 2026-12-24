from datetime import datetime
import re

from aiogram.types import InlineKeyboardMarkup

from app.dates import format_date
from app.dialogs.core import Field, DialogConflict, button
from app.dialogs import selections
from app.money import money
from app.services.access import AccessDenied, InvalidAction
from app.services.collections import CollectionService


def parse_day(value):
    if not isinstance(value, str) or not re.fullmatch(r'\d{2}\.\d{2}\.\d{4}', value):
        raise InvalidAction
    return datetime.strptime(value, '%d.%m.%Y').date()


class CollectionForm:
    title = 'Создание сбора'
    fields = ()
    branch_fields = ('kind', 'contribution_kind')

    def fields_for(self, draft):
        values = draft['values']
        fields = [Field('kind', 'Тип', 'Выберите тип сбора.', choices=True)]
        if values.get('kind') == 'birthday':
            fields.append(Field('beneficiary_id', 'Именинник', 'Выберите именинника.', choices=True, searchable=True))
        elif values.get('kind') == 'event':
            fields.append(Field('event_id', 'Событие', 'Выберите событие.', choices=True, searchable=True))
        fields += [
            Field('title', 'Название', 'Введите название сбора, до 200 символов. Например, тестовый подарок.'),
            Field('deadline', 'Срок', 'Введите срок ДД.ММ.ГГГГ.'),
            Field('contribution_kind', 'Тип взноса', 'Выберите предложенный взнос.', choices=True),
        ]
        if values.get('contribution_kind') == 'fixed':
            fields.append(Field('fixed_amount', 'Взнос', 'Введите положительную сумму, максимум два знака после точки. Например, 25.50.'))
        fields += [
            Field('target', 'Цель', 'Введите цель сбора или пропустите.', optional=True),
            Field('currency', 'Валюта', 'Выберите валюту или введите три заглавные латинские буквы.', choices=True, custom=True),
            Field('responsible_telegram_id', 'Ответственный', 'Выберите ответственного или пропустите, чтобы назначить вас.', optional=True, choices=True, searchable=True),
            Field('excluded', 'Исключения', 'По умолчанию участвуют активные сотрудники по правилам сервиса. Выберите исключения или пропустите.',
                  optional=True, choices=True, multiple=True, searchable=True),
        ]
        return fields

    async def authorize(self, session, actor_id, private, draft=None):
        await CollectionService(session).authorize(actor_id, private, staff=True)

    async def initial(self, session, actor_id, private, target):
        await self.authorize(session, actor_id, private)
        return {'currency': 'BYN'}, None

    async def options(self, session, actor_id, draft, field):
        if field.key == 'contribution_kind':
            return [('fixed', 'Фиксированный'), ('variable', 'Произвольный')]
        if field.key == 'kind':
            return [('birthday', 'День рождения'), ('event', 'Корпоративное событие'), ('general', 'Общий сбор')]
        if field.key in ('beneficiary_id', 'excluded'):
            actor = await CollectionService(session).access.require(actor_id, private=True)
            excluded_id = actor.employee_id if field.key == 'beneficiary_id' else draft['values'].get('beneficiary_id')
            return await selections.employees(session, actor_id, draft, exclude_id=excluded_id)
        if field.key == 'event_id':
            return await selections.events(session, actor_id, draft)
        if field.key == 'responsible_telegram_id':
            return await selections.users(session, actor_id, draft, staff=True)
        return [('BYN', 'BYN'), ('RUB', 'RUB'), ('USD', 'USD'), ('EUR', 'EUR')]

    def values(self, draft):
        values = {key: value for key, value in draft['values'].items()
                  if key in {'title', 'deadline', 'fixed_amount', 'target', 'responsible_telegram_id'}}
        if draft['values'].get('contribution_kind') == 'variable':
            values['fixed_amount'] = None
        if values.get('deadline'):
            values['deadline'] = parse_day(values['deadline'])
        return values

    async def validate(self, session, draft, field, value):
        values = dict(draft['values'])
        if field.key in ('beneficiary_id', 'event_id', 'responsible_telegram_id'):
            value = int(value) if value is not None else None
        values[field.key] = value
        if field.key == 'kind':
            values.pop('excluded', None)
            values.pop('beneficiary_id', None)
            values.pop('event_id', None)
        service = CollectionService(session)
        candidate = self.values({'values': values})
        service._values({'title': 'Сбор', 'deadline': await service._today(), **candidate})
        if field.key == 'deadline' and candidate['deadline'] < await service._today():
            raise InvalidAction
        if not re.fullmatch('[A-Z]{3}', values.get('currency', 'BYN')):
            raise InvalidAction
        return values

    async def preview(self, session, draft):
        values = draft['values']
        clean = CollectionService(session)._values(self.values(draft))
        if values.get('kind') == 'birthday' and not values.get('beneficiary_id'):
            raise InvalidAction
        if values.get('kind') == 'event' and not values.get('event_id'):
            raise InvalidAction
        subject = 'Общий сбор'
        if values.get('kind') == 'birthday':
            from app.services.employees import EmployeeService
            person = await EmployeeService(session).get(draft['actor_id'], values['beneficiary_id'], private=True)
            subject = f'Именинник — {person.last_name} {person.first_name}'
        elif values.get('kind') == 'event':
            from app.services.calendar import CalendarService
            event, _ = await CalendarService(session).inspect(draft['actor_id'], values['event_id'], private=True)
            subject = f'Событие — {event.title}'
        return (subject + f'\nСоздать сбор «{clean["title"]}»?\nСрок — {format_date(clean["deadline"])}\n'
                f'Взнос — {clean["fixed_amount"] if clean["fixed_amount"] is not None else "произвольный"} '
                f'{values["currency"]}\nЦель — {clean["target"] if clean["target"] is not None else "не задана"}\n'
                f'Исключено сотрудников — {len(values.get("excluded") or [])}. Добровольные отказы сохраняются.')

    async def save(self, session, actor_id, draft):
        values = draft['values']
        identifier = await CollectionService(session).create(
            actor_id, self.values(draft), private=True, currency=values['currency'],
            beneficiary_id=values.get('beneficiary_id') if values['kind'] == 'birthday' else None,
            event_id=values.get('event_id') if values['kind'] == 'event' else None)
        for employee_id in values.get('excluded') or []:
            await CollectionService(session).set_member(actor_id, identifier, int(employee_id), False, private=True)
        return 'Сбор создан.', InlineKeyboardMarkup(inline_keyboard=[[button('Открыть сбор', f'collect:card:{identifier}')]])


class MoneyForm:
    title = 'Денежная операция'
    fields = (
        Field('employee_id', 'Участник', 'Выберите участника.', choices=True),
        Field('kind', 'Операция', 'Выберите операцию.', choices=True),
        Field('amount', 'Сумма', 'Введите сумму. Для «Сдал полностью» пропустите, чтобы учесть оставшийся взнос.', optional=True),
    )

    def fields_for(self, draft):
        if draft['values'].get('fixed') is None:
            return [*self.fields[:2], Field('amount', 'Сумма', 'Введите сумму, например 10.50.')]
        return self.fields

    async def authorize(self, session, actor_id, private, draft=None):
        service = CollectionService(session)
        actor = await service.authorize(actor_id, private, staff=True)
        if draft:
            collection = await service._get(actor, draft['target'])
            if collection.status == 'archived' or not service.responsible(actor, collection):
                raise AccessDenied

    async def initial(self, session, actor_id, private, target):
        await self.authorize(session, actor_id, private, {'target': target})
        report = await CollectionService(session).report(actor_id, target, private=private)
        return {'fixed': str(report['fixed_amount']) if report['fixed_amount'] is not None else None,
                'status': report['status']}, None

    async def options(self, session, actor_id, draft, field):
        if field.key == 'employee_id':
            return await selections.members(session, actor_id, draft)
        return ([('refund', 'Возврат')] if draft['values']['status'] == 'closed' else
                [('full', 'Сдал полностью'), ('payment', 'Внести сумму'), ('refund', 'Возврат')])

    async def amount(self, session, draft):
        service = CollectionService(session)
        balance = await service.participant_balance(
            draft['actor_id'], draft['target'], int(draft['values']['employee_id']), private=True)
        if draft['values']['kind'] == 'full' and balance['remaining'] is not None:
            return money(str(balance['remaining']), positive=True)
        return money(draft['values'].get('amount'), positive=True)

    async def validate(self, session, draft, field, value):
        values = dict(draft['values'])
        if field.key == 'amount' and value is not None:
            money(value, positive=True)
        values[field.key] = value
        if field.key == 'amount':
            values['expected_amount'] = str(await self.amount(session, {**draft, 'values': values}))
        return values

    async def preview(self, session, draft):
        amount = await self.amount(session, draft)
        report = await CollectionService(session).report(draft['actor_id'], draft['target'], private=True)
        return f'Подтвердите {"возврат" if draft["values"]["kind"] == "refund" else "взнос"} — {amount:.2f} {report["currency"]}.'

    async def save(self, session, actor_id, draft):
        service = CollectionService(session)
        await service.access_repo.lock_changes()
        amount = await self.amount(session, draft)
        if str(amount) != draft['values']['expected_amount']:
            raise DialogConflict(('Остаток изменился. Проверьте сумму и начните операцию заново.',
                                  InlineKeyboardMarkup(inline_keyboard=[[button('К сбору', f'collect:card:{draft["target"]}')]])))
        await service.record(actor_id, draft['target'], int(draft['values']['employee_id']), str(amount),
                             'refund' if draft['values']['kind'] == 'refund' else 'payment',
                             f'fsm:{actor_id}:{draft["run"]}', private=True)
        return 'Операция учтена.', InlineKeyboardMarkup(inline_keyboard=[[button('К сбору', f'collect:card:{draft["target"]}')]])


class CollectionEditForm(CollectionForm):
    title = 'Редактирование сбора'
    review_first = True

    def fields_for(self, draft):
        if draft['values']['status'] == 'closed':
            return [Field('gift_cost', 'Расходы', 'Введите сумму расходов. Например, 25.50.')]
        return [field for field in super().fields_for(draft)
                if field.key not in ('kind', 'beneficiary_id', 'event_id', 'currency', 'excluded')] + [
                    Field('gift_cost', 'Расходы', 'Введите сумму расходов. Например, 25.50.')]

    async def initial(self, session, actor_id, private, target):
        service = CollectionService(session)
        actor = await service.authorize(actor_id, private, staff=True)
        row = await service._get(actor, target)
        if row.status == 'archived':
            raise InvalidAction
        values = {key: getattr(row, key) for key in ('title', 'deadline', 'fixed_amount', 'target', 'gift_cost', 'status', 'currency')}
        values['contribution_kind'] = 'fixed' if row.fixed_amount is not None else 'variable'
        values['deadline'] = row.deadline.strftime('%d.%m.%Y')
        for key in ('fixed_amount', 'target', 'gift_cost'):
            values[key] = str(values[key]) if values[key] is not None else None
        snapshot = {key: str(getattr(row, key)) for key in ('title', 'deadline', 'fixed_amount', 'target', 'gift_cost', 'status', 'responsible_id')}
        return values, snapshot

    def values(self, draft):
        values = super().values(draft)
        if 'gift_cost' in draft['values']:
            values['gift_cost'] = draft['values']['gift_cost']
        return values

    async def save(self, session, actor_id, draft):
        service = CollectionService(session)
        await service.access_repo.lock_changes()
        actor = await service.authorize(actor_id, True, staff=True)
        row = await service._get(actor, draft['target'])
        if any(str(getattr(row, key)) != value for key, value in draft['snapshot'].items()):
            raise DialogConflict(('Параметры сбора изменились. Откройте актуальную карточку.',
                                  InlineKeyboardMarkup(inline_keyboard=[[button('К сбору', f'collect:card:{row.id}')]])))
        data = self.values(draft) if row.status == 'open' else {'gift_cost': draft['values']['gift_cost']}
        await service.update(actor_id, row.id, data, private=True)
        return 'Сбор обновлён.', InlineKeyboardMarkup(inline_keyboard=[[button('К сбору', f'collect:card:{row.id}')]])


class MemberForm:
    title = 'Участие в сборе'
    fields = (
        Field('employee_id', 'Сотрудник', 'Выберите сотрудника.', choices=True, searchable=True),
        Field('included', 'Участие', 'Включить сотрудника в сбор или исключить? Добровольный отказ сохраняется.', choices=True),
    )

    async def authorize(self, session, actor_id, private, draft=None):
        service = CollectionService(session)
        actor = await service.authorize(actor_id, private, staff=True)
        if draft:
            await service._get(actor, draft['target'])

    async def initial(self, session, actor_id, private, target):
        await self.authorize(session, actor_id, private, {'target': target})
        return {}, None

    async def options(self, session, actor_id, draft, field):
        if field.key == 'employee_id':
            return await selections.employees(session, actor_id, draft)
        return [('yes', 'Включить'), ('no', 'Исключить')]

    async def validate(self, session, draft, field, value):
        return {**draft['values'], field.key: value}

    async def preview(self, session, draft):
        return 'Изменить участие выбранного сотрудника? Добровольный отказ будет сохранён.'

    async def save(self, session, actor_id, draft):
        await CollectionService(session).set_member(actor_id, draft['target'], int(draft['values']['employee_id']),
                                                    draft['values']['included'] == 'yes', private=True)
        return 'Участие обновлено.', InlineKeyboardMarkup(inline_keyboard=[[button('К сбору', f'collect:card:{draft["target"]}')]])


class KnownMoneyForm(MoneyForm):
    title = 'Учёт известной операции'

    def fields_for(self, draft):
        return [
            Field('employee_id', 'Сотрудник', 'Выберите сотрудника для известной операции.', choices=True, searchable=True),
            self.fields[1],
            Field('amount', 'Сумма', 'Введите известную сумму, максимум два знака после точки. Например, 10.50.'),
        ]

    async def authorize(self, session, actor_id, private, draft=None):
        service = CollectionService(session)
        actor = await service.authorize(actor_id, private, staff=True)
        if draft:
            row = await service._get(actor, draft['target'])
            if row.status == 'archived':
                raise AccessDenied

    async def initial(self, session, actor_id, private, target):
        await self.authorize(session, actor_id, private, {'target': target})
        report = await CollectionService(session).report(actor_id, target, private=private)
        return {'fixed': None, 'status': report['status']}, None

    async def options(self, session, actor_id, draft, field):
        if field.key == 'employee_id':
            from app.services.employees import EmployeeService
            rows, _ = await EmployeeService(session).search(actor_id, private=True, status='all',
                query=draft.get('query', ''), page=draft.get('choice_page', 0))
            return [(str(row.id), f'{row.last_name} {row.first_name}') for row in rows]
        return [('refund', 'Возврат')] if draft['values']['status'] == 'closed' else [
            ('payment', 'Внести известную сумму'), ('refund', 'Возврат')]

    async def amount(self, session, draft):
        return money(draft['values'].get('amount'), positive=True)
