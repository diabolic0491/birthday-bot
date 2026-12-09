from sqlalchemy import or_, select

from app.models import AuditLog, Collection, Role
from app.repositories.access import AccessRepository
from app.repositories.collections import visible_collection
from app.services.access import AccessService, InvalidAction


class AuditService:
    def __init__(self, session):
        self.session = session

    async def journal(self, actor_id, *, private, page=0):
        actor = await AccessService(AccessRepository(self.session)).require(actor_id, private=private, roles={Role.ADMIN})
        if type(page) is not int or not 0 <= page <= 10000:
            raise InvalidAction
        visible = select(Collection.id).where(visible_collection(actor), Collection.responsible_id == actor.id)
        rows = list(await self.session.scalars(select(AuditLog).where(or_(
            AuditLog.collection_id.is_(None), AuditLog.collection_id.in_(visible),
        )).order_by(AuditLog.id.desc()).offset(page * 10).limit(10)))
        # Individual amounts/details are available only in the responsible person's collection audit.
        return [{'id': row.id, 'actor_id': row.actor_id, 'entity': row.entity, 'entity_id': row.entity_id,
                 'action': row.action, 'created_at': row.created_at} for row in rows]
