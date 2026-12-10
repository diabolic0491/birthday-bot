import re
from datetime import date
from zoneinfo import ZoneInfo

from sqlalchemy import select

from app.models import AuditLog, Collection, CollectionHiddenUser, CollectionParticipant, ContributionTransaction, Employee, Role
from app.money import money, ZERO
from app.repositories.access import AccessRepository
from app.repositories.collections import CollectionRepository, audit, visible_collection
from app.services.calendar import CalendarService
from app.services.access import AccessDenied, AccessService, InvalidAction
from app.services.collection_privacy import bind_beneficiary_identity, choose_responsible
from app.services.reminders import ReminderService


STAFF = {Role.ADMIN, Role.MANAGER}
class _HistoricalCollectionService:
    def __init__(self, session):
        self.session = session
        self.repo = CollectionRepository(session)
        self.access_repo = AccessRepository(session)
        self.access = AccessService(self.access_repo)

    async def authorize(self, actor_id, private, *, write=False, staff=False):
        if write:
            await self.access_repo.lock_changes()
        return await self.access.require(actor_id, private=private, roles=STAFF if staff else None)

    async def _get(self, actor, collection_id):
        if type(collection_id) is not int or collection_id <= 0:
            raise AccessDenied
        collection = await self.repo.get_visible(actor, collection_id)
        if collection is None:
            # Missing and birthday-hidden collections have the same response.
            raise AccessDenied
        return collection

    async def _today(self):
        settings = await ReminderService(self.session).repo.settings()
        return (await self.access_repo.now()).astimezone(ZoneInfo(settings.timezone)).date()

    async def _employee(self, employee_id, *, active=True):
        if type(employee_id) is not int or employee_id <= 0:
            raise InvalidAction
        employee = await self.access_repo.employee(employee_id)
        if employee is None or (active and not employee.is_active):
            raise InvalidAction
        return employee

    async def _responsible(self, beneficiary_id, telegram_id, default, hidden=()):
        preferred = default
        if telegram_id is not None:
            user = await self.access_repo.user(telegram_id)
            if user is None:
                raise InvalidAction
            await self.access.require(telegram_id, private=True, roles=STAFF)
            preferred = user.id
        return await choose_responsible(self.session, beneficiary_id, hidden, preferred=preferred)

    def _values(self, data, collection=None):
        fields = {'title', 'deadline', 'target', 'fixed_amount', 'gift_cost', 'responsible_telegram_id'}
        if not isinstance(data, dict) or not data or data.keys() - fields:
            raise InvalidAction
        values = {key: getattr(collection, key) for key in fields - {'responsible_telegram_id'}} if collection else {}
        values.update({key: value for key, value in data.items() if key != 'responsible_telegram_id'})
        title = values.get('title')
        if not isinstance(title, str) or not 1 <= len(title.strip()) <= 200 or any(ord(char) < 32 for char in title):
            raise InvalidAction
        values['title'] = title.strip()
        if type(values.get('deadline')) is not date or values['deadline'].year > 9998:
            raise InvalidAction
        values['target'] = money(values.get('target'), optional=True)
        values['fixed_amount'] = money(values.get('fixed_amount'), optional=True, positive=True)
        values['gift_cost'] = money(values.get('gift_cost', ZERO))
        return values

    async def create(self, actor_id, data, *, private, beneficiary_id=None, currency='BYN', event_id=None):
        actor = await self.authorize(actor_id, private, write=True, staff=True)
        if event_id is not None:
            await CalendarService(self.session).inspect(actor_id, event_id, private=private)
        if beneficiary_id is not None:
            await self._employee(beneficiary_id)
            if actor.employee_id == beneficiary_id:
                raise AccessDenied
        if not isinstance(currency, str) or not re.fullmatch('[A-Z]{3}', currency):
            raise InvalidAction
        values = self._values(data)
        today = await self._today()
        if values['deadline'] < today:
            raise InvalidAction
        responsible = await self._responsible(beneficiary_id, data.get('responsible_telegram_id'), actor.id)
        collection = Collection(**values, event_id=event_id, beneficiary_id=beneficiary_id, responsible_id=responsible,
                                created_by_id=actor.id, currency=currency, opened_on=today)
        self.session.add(collection)
        await self.session.flush()
        employees = list(await self.session.scalars(select(Employee).where(Employee.is_active.is_(True))))
        for employee in employees:
            if employee.id != beneficiary_id:
                self.session.add(CollectionParticipant(collection_id=collection.id, employee_id=employee.id))
        if beneficiary_id is not None:
            beneficiary_user = await self.access_repo.employee_user(beneficiary_id)
            if beneficiary_user:
                await bind_beneficiary_identity(self.session, beneficiary_id, beneficiary_user.id)
        audit(self.session, actor.id, 'collection', collection.id, 'created',
              {'responsible_id': collection.responsible_id}, collection.id)
        await self.session.flush()
        return collection.id

    async def update(self, actor_id, collection_id, data, *, private):
        actor = await self.authorize(actor_id, private, write=True, staff=True)
        collection = await self._get(actor, collection_id)
        if not isinstance(data, dict):
            raise InvalidAction
        if collection.status == 'archived' or (collection.status == 'closed' and set(data) != {'gift_cost'}):
            raise InvalidAction
        values = self._values(data, collection)
        if collection.status == 'open' and values['deadline'] < await self._today():
            raise InvalidAction
        before = {key: str(getattr(collection, key)) for key in values}
        if 'responsible_telegram_id' in data:
            hidden = list(await self.session.scalars(select(CollectionHiddenUser.user_id).where(
                CollectionHiddenUser.collection_id == collection_id)))
            collection.responsible_id = await self._responsible(collection.beneficiary_id,
                                                               data['responsible_telegram_id'], actor.id, hidden)
        for key, value in values.items():
            setattr(collection, key, value)
        audit(self.session, actor.id, 'collection', collection.id, 'updated',
              {'before': before, 'after': {key: str(value) for key, value in values.items()},
               'responsible_id': collection.responsible_id}, collection.id)
        await self.session.flush()

    async def list(self, actor_id, *, private, page=0, status='open'):
        actor = await self.authorize(actor_id, private)
        self._page(page)
        if status not in {'open', 'closed', 'archived', 'all'}:
            raise InvalidAction
        query = select(Collection).where(visible_collection(actor))
        if status != 'all':
            query = query.where(Collection.status == status)
        rows = list(await self.session.scalars(query.order_by(Collection.id.desc()).offset(page * 8).limit(8)))
        return [{'id': row.id, 'title': row.title, 'deadline': row.deadline, 'status': row.status} for row in rows]

    def _page(self, page):
        if type(page) is not int or not 0 <= page <= 10000:
            raise InvalidAction

    def responsible(self, actor, collection):
        return actor.role in STAFF and actor.id == collection.responsible_id

    async def report(self, actor_id, collection_id, *, private):
        actor = await self.authorize(actor_id, private)
        collection = await self._get(actor, collection_id)
        total = await self.repo.net(collection_id)
        member = await self.repo.member(collection_id, actor.employee_id) if actor.employee_id else None
        own = None
        if member:
            paid = await self.repo.net(collection_id, member.id)
            own = {'employee_id': member.employee_id, 'paid': paid, 'included': member.included,
                   'opted_out': member.opted_out,
                   'remaining': max(ZERO, collection.fixed_amount - paid) if collection.fixed_amount is not None else None}
        return {key: getattr(collection, key) for key in (
            'id', 'title', 'deadline', 'currency', 'status', 'target', 'fixed_amount', 'gift_cost', 'responsible_id', 'event_id'
        )} | {'total': total, 'balance': total - collection.gift_cost,
             'remaining': max(ZERO, collection.target - total) if collection.target is not None else None,
             'is_responsible': self.responsible(actor, collection), 'own': own}

    async def set_member(self, actor_id, collection_id, employee_id, included, *, private):
        actor = await self.authorize(actor_id, private, write=True, staff=True)
        collection = await self._get(actor, collection_id)
        if collection.status != 'open' or type(included) is not bool:
            raise InvalidAction
        await self._employee(employee_id, active=included)
        if employee_id == collection.beneficiary_id:
            raise AccessDenied
        member = await self.repo.member(collection_id, employee_id)
        if member is None:
            member = CollectionParticipant(collection_id=collection_id, employee_id=employee_id, included=included)
            self.session.add(member)
        else:
            member.included = included
        audit(self.session, actor.id, 'participant', employee_id, 'included' if included else 'excluded', {}, collection_id)
        await self.session.flush()

    async def participation(self, actor_id, collection_id, join, *, private):
        actor = await self.authorize(actor_id, private, write=True)
        collection = await self._get(actor, collection_id)
        member = await self.repo.member(collection_id, actor.employee_id) if actor.employee_id else None
        if collection.status != 'open' or member is None or type(join) is not bool:
            raise InvalidAction
        member.opted_out = not join
        audit(self.session, actor.id, 'participant', member.employee_id, 'joined' if join else 'opted_out', {}, collection_id)
        await self.session.flush()

    async def record(self, actor_id, collection_id, employee_id, amount, kind, operation_key, *, private):
        actor = await self.authorize(actor_id, private, write=True, staff=True)
        collection = await self._get(actor, collection_id)
        value = money(amount, positive=True)
        if kind not in {'payment', 'refund'} or not isinstance(operation_key, str) or not 1 <= len(operation_key) <= 100:
            raise InvalidAction
        member = await self.repo.member(collection_id, employee_id)
        if member is None or employee_id == collection.beneficiary_id:
            raise InvalidAction
        signed = value if kind == 'payment' else -value
        existing = await self.repo.operation(collection_id, operation_key)
        if existing:
            if (existing.author_id, existing.participant_id, existing.amount, existing.kind) != (actor.id, member.id, signed, kind):
                raise InvalidAction
            return
        if collection.status == 'archived' or (collection.status == 'closed' and kind != 'refund'):
            raise InvalidAction
        if kind == 'payment':
            await self._employee(employee_id)
            if not member.included or member.opted_out:
                raise InvalidAction
        net = await self.repo.net(collection_id, member.id)
        if net + signed < 0:
            raise InvalidAction
        self.session.add(ContributionTransaction(collection_id=collection_id, participant_id=member.id,
                                               author_id=actor.id, kind=kind, amount=signed, operation_key=operation_key))
        audit(self.session, actor.id, 'contribution', member.id, kind, {'amount': str(signed)}, collection_id)
        await self.session.flush()

    async def transition(self, actor_id, collection_id, status, *, private):
        actor = await self.authorize(actor_id, private, write=True, staff=True)
        collection = await self._get(actor, collection_id)
        if (collection.status, status) not in {('open', 'closed'), ('closed', 'archived')}:
            raise InvalidAction
        collection.status = status
        audit(self.session, actor.id, 'collection', collection.id, status, {}, collection.id)
        await self.session.flush()

    async def participant_balance(self, actor_id, collection_id, employee_id, *, private):
        actor = await self.authorize(actor_id, private)
        collection = await self._get(actor, collection_id)
        if not self.responsible(actor, collection):
            raise AccessDenied
        member = await self.repo.member(collection_id, employee_id)
        if member is None:
            raise InvalidAction
        paid = await self.repo.net(collection_id, member.id)
        return {'paid': paid, 'remaining': max(ZERO, collection.fixed_amount - paid)
                if collection.fixed_amount is not None else None}

    async def participants(self, actor_id, collection_id, *, private, page=0):
        actor = await self.authorize(actor_id, private)
        collection = await self._get(actor, collection_id)
        if not self.responsible(actor, collection):
            raise AccessDenied
        self._page(page)
        rows = (await self.session.execute(select(CollectionParticipant, Employee).join(
            Employee, CollectionParticipant.employee_id == Employee.id).where(
            CollectionParticipant.collection_id == collection_id).order_by(Employee.id).offset(page * 10).limit(10))).all()
        return [{'employee_id': employee.id, 'name': f'{employee.last_name} {employee.first_name}',
                 'paid': await self.repo.net(collection_id, member.id), 'included': member.included,
                 'opted_out': member.opted_out, 'active': employee.is_active} for member, employee in rows]

    async def history(self, actor_id, collection_id, *, private, page=0, audit_only=False):
        actor = await self.authorize(actor_id, private)
        collection = await self._get(actor, collection_id)
        self._page(page)
        if audit_only:
            if not self.responsible(actor, collection):
                raise AccessDenied
            query = select(AuditLog).where(AuditLog.collection_id == collection_id)
            model = AuditLog
        else:
            model = ContributionTransaction
            query = select(model).where(model.collection_id == collection_id)
            if not self.responsible(actor, collection):
                member = await self.repo.member(collection_id, actor.employee_id) if actor.employee_id else None
                if member is None:
                    raise AccessDenied
                query = query.where(model.participant_id == member.id)
        return list(await self.session.scalars(query.order_by(model.id.desc()).offset(page * 10).limit(10)))

    async def reminder_count(self, actor_id, collection_id, *, private):
        actor = await self.authorize(actor_id, private, staff=True)
        collection = await self._get(actor, collection_id)
        if collection.status != 'open' or collection.deadline < await self._today():
            raise InvalidAction
        from app.models import RecipientChat
        from app.services.collection_notifications import CollectionNotifications
        notifications = CollectionNotifications(self.session)
        recipients = await self.session.scalars(select(RecipientChat).where(RecipientChat.kind == 'private'))
        return sum([await notifications.recipient_member(collection, row) is not None for row in recipients])

    async def remind(self, actor_id, collection_id, operation_key, *, private):
        actor = await self.authorize(actor_id, private, write=True, staff=True)
        collection = await self._get(actor, collection_id)
        if collection.status != 'open' or collection.deadline < await self._today():
            raise InvalidAction
        if not isinstance(operation_key, str) or not 1 <= len(operation_key) <= 100:
            raise InvalidAction
        from app.services.collection_notifications import CollectionNotifications
        await CollectionNotifications(self.session).manual(collection, operation_key)
        audit(self.session, actor.id, 'collection', collection.id, 'manual_reminder', {}, collection_id)


class CollectionService(_HistoricalCollectionService):
    """Retired runtime API. Historical implementation is for integrity tests only."""

    async def authorize(self, actor_id, private, *, write=False, staff=False):
        from app.services.access import SectionUnavailable
        raise SectionUnavailable
