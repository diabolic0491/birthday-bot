import hashlib
from datetime import timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select

from app.dates import format_date
from app.models import Collection, Employee, RecipientChat, User
from app.reminder_dates import delivery_window
from app.repositories.access import AccessRepository
from app.repositories.collections import CollectionRepository
from app.repositories.notifications import NotificationRepository
from app.services.reminders import ReminderService


class CollectionNotifications:
    def __init__(self, session):
        self.session = session
        self.repo = CollectionRepository(session)
        self.notifications = NotificationRepository(session)
        self.reminders = ReminderService(session)

    def dates(self, collection):
        dates = {collection.opened_on: ['opening']}
        for offset in (3, 1, 0):
            dates.setdefault(collection.deadline - timedelta(days=offset), []).append(str(offset))
        return dates

    async def recipient_member(self, collection, recipient):
        if (recipient is None or recipient.kind != 'private' or collection.status != 'open'
                or not await self.reminders.eligible(recipient)):
            return None
        if collection.beneficiary_id is not None:
            beneficiary = await self.session.get(Employee, collection.beneficiary_id)
            if beneficiary is None or not beneficiary.is_active:
                return None
        actor = await self.session.get(User, recipient.user_id, populate_existing=True)
        if actor is None or actor.employee_id is None or not await self.repo.get_visible(actor, collection.id):
            return None
        member = await self.repo.member(collection.id, actor.employee_id)
        if member is None or not member.included or member.opted_out:
            return None
        paid = await self.repo.net(collection.id, member.id)
        if paid >= (collection.fixed_amount if collection.fixed_amount is not None else 0) and (
            collection.fixed_amount is not None or paid > 0
        ):
            return None
        return member, paid

    async def _queue(self, collection, recipient, day, reasons, settings, *, manual_key=None, now=None):
        due, expiry = delivery_window(day, settings)
        if manual_key is not None:
            event_key = f'collection:{collection.id}:manual:{hashlib.sha256(manual_key.encode()).hexdigest()[:24]}'
            due, kind = now, 'collection_manual'
        else:
            event_key, kind = f'collection:{collection.id}', 'collection'
            if 'opening' in reasons:
                due = min(due, collection.created_at)
        await self.notifications.save_intent(dict(
            event_key=event_key, collection_id=collection.id, occurrence=collection.opened_on,
            recipient_id=recipient.id, scheduled_day=day, kind=kind, reasons=reasons,
            due_at=due, expires_at=expiry, next_attempt_at=due,
        ))

    async def plan(self, now):
        settings = await self.notifications.settings()
        today = now.astimezone(ZoneInfo(settings.timezone)).date()
        collections = list(await self.session.scalars(select(Collection).where(
            Collection.status == 'open', Collection.deadline >= today)))
        recipients = list(await self.session.scalars(select(RecipientChat).where(
            RecipientChat.kind == 'private', RecipientChat.enabled.is_(True))))
        count = 0
        for collection in collections:
            for recipient in recipients:
                if await self.recipient_member(collection, recipient) is None:
                    continue
                for day, reasons in self.dates(collection).items():
                    if today <= day <= today + timedelta(days=7):
                        await self._queue(collection, recipient, day, reasons, settings)
                        count += 1
        return count

    async def manual(self, collection, operation_key):
        now = await AccessRepository(self.session).now()
        settings = await self.notifications.settings()
        today = now.astimezone(ZoneInfo(settings.timezone)).date()
        for recipient in await self.session.scalars(select(RecipientChat).where(RecipientChat.kind == 'private')):
            if await self.recipient_member(collection, recipient) is not None:
                await self._queue(collection, recipient, today, ['manual'], settings, manual_key=operation_key, now=now)

    async def prepare(self, row, now):
        collection = await self.session.get(Collection, row.collection_id, populate_existing=True)
        recipient = await self.session.get(RecipientChat, row.recipient_id)
        if collection is None or row.kind not in {'collection', 'collection_manual'}:
            return None, 'collection_unavailable'
        eligible = await self.recipient_member(collection, recipient)
        if eligible is None:
            return None, 'collection_ineligible'
        settings = await self.notifications.settings()
        today = now.astimezone(ZoneInfo(settings.timezone)).date()
        if today > collection.deadline or row.occurrence != collection.opened_on:
            return None, 'expired'
        due, expiry = delivery_window(row.scheduled_day, settings)
        if row.kind == 'collection':
            reasons = self.dates(collection).get(row.scheduled_day)
            if not reasons:
                return None, 'schedule_changed'
            if 'opening' in reasons:
                due = min(due, collection.created_at)
            row.reasons = reasons
        else:
            due = row.due_at
        row.due_at, row.expires_at = due, expiry
        if now >= expiry:
            return None, 'expired'
        if now < due:
            return None, 'not_due'
        if row.attempts > 8:
            return None, 'attempts_exhausted'
        _, paid = eligible
        text = (f'Добровольный сбор: {collection.title}\nСрок: {format_date(collection.deadline)}.\n'
                f'Ваш учтённый взнос: {paid:.2f} {collection.currency}.\n')
        if collection.fixed_amount is not None:
            text += f'До предложенного взноса: {max(0, collection.fixed_amount - paid):.2f} {collection.currency}.\n'
        text += f'Участие добровольное. Отказаться: /collection_optout {collection.id}'
        return (recipient.chat_id, text), None
