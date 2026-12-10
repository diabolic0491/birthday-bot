"""Old financial notifications are suppressed while ledger/history remain intact."""
from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.models import NotificationLog, RecipientChat
from app.services.access import SectionUnavailable
from app.services.audit import AuditService
from app.services.collection_notifications import CollectionNotifications
from app.services.notifications import NotificationWorker
from tests.test_collections import setup
from tests.test_notifications import NOW, Sender, logs, plan


@pytest.mark.parametrize('status', ['pending', 'retry', 'sending', 'sent'])
@pytest.mark.parametrize('kind', ['collection', 'collection_manual'])
async def test_retired_old_queue_never_delivers_and_keeps_financial_history(db, status, kind):
    identifier, _, _, participant = await setup(db)
    await db.historical_collections('record', 10001, identifier, participant.id, '3.25', 'payment', 'historical', private=True)
    recipient = await db.reminders('started', 10001, private=True)
    async with db.sessions.begin() as session:
        session.add(NotificationLog(event_key=f'collection:{identifier}', collection_id=identifier,
            occurrence=NOW.date(), recipient_id=recipient.id, scheduled_day=NOW.date(), kind=kind,
            reasons=['opening', '3'], due_at=NOW, expires_at=NOW + timedelta(days=1), next_attempt_at=NOW,
            status=status, claim_token='old' if status == 'sending' else None,
            lease_until=NOW + timedelta(minutes=2) if status == 'sending' else None))
    sender = Sender()
    await plan(db)
    await NotificationWorker(db.sessions, sender).run_one(NOW)
    row = (await logs(db))[0]
    assert row.status == ('sent' if status == 'sent' else 'skipped') and sender.calls == []
    assert row.uncertain == (status == 'sending')
    assert (await db.historical_collections('report', 10001, identifier, private=True))['total'] == Decimal('3.25')
    async with db.sessions() as session:
        assert await CollectionNotifications(session).plan(NOW) == 0
        assert (await CollectionNotifications(session).prepare(row, NOW))[0] is None
        with pytest.raises(SectionUnavailable):
            await CollectionNotifications(session).manual(None, 'manual')
        assert not any(row['entity'] in {'collection', 'contribution'} for row in await AuditService(session).journal(10001, private=True))
    assert not any(row.collection_id for row in await db.reminders('journal', 10001, private=True))
