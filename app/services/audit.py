from sqlalchemy import select

from app.models import AuditLog, Role
from app.repositories.access import AccessRepository
from app.services.access import AccessService, InvalidAction


class AuditService:
    def __init__(self, session):
        self.session = session

    async def journal(self, actor_id, *, private, page=0):
        await AccessService(AccessRepository(self.session)).require(actor_id, private=private, roles={Role.ADMIN})
        if type(page) is not int or not 0 <= page <= 10000:
            raise InvalidAction
        rows = list(await self.session.scalars(select(AuditLog).where(AuditLog.collection_id.is_(None)).order_by(AuditLog.id.desc()).offset(page * 10).limit(10)))
        # Financial history remains stored but is excluded from the active journal.
        return [{'id': row.id, 'actor_id': row.actor_id, 'entity': row.entity, 'entity_id': row.entity_id,
                 'action': row.action, 'created_at': row.created_at} for row in rows]
