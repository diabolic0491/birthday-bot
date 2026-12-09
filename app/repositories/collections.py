from decimal import Decimal

from sqlalchemy import exists, func, or_, select

from app.models import AuditLog, Collection, CollectionHiddenUser, CollectionParticipant, ContributionTransaction, Role


def visible_collection(actor):
    hidden = exists(select(CollectionHiddenUser.user_id).where(
        CollectionHiddenUser.collection_id == Collection.id, CollectionHiddenUser.user_id == actor.id,
    ))
    predicate = ~hidden
    if actor.employee_id is not None:
        predicate &= or_(Collection.beneficiary_id.is_(None), Collection.beneficiary_id != actor.employee_id)
    if actor.role not in {Role.ADMIN, Role.MANAGER}:
        predicate &= exists(select(CollectionParticipant.id).where(
            CollectionParticipant.collection_id == Collection.id, CollectionParticipant.employee_id == actor.employee_id,
        ))
    return predicate


class CollectionRepository:
    def __init__(self, session):
        self.session = session

    async def get_visible(self, actor, collection_id):
        return await self.session.scalar(select(Collection).where(Collection.id == collection_id, visible_collection(actor))
                                         .execution_options(populate_existing=True))

    async def member(self, collection_id, employee_id):
        return await self.session.scalar(select(CollectionParticipant).where(
            CollectionParticipant.collection_id == collection_id, CollectionParticipant.employee_id == employee_id,
        ).execution_options(populate_existing=True))

    async def net(self, collection_id, participant_id=None):
        query = select(func.coalesce(func.sum(ContributionTransaction.amount), 0)).where(
            ContributionTransaction.collection_id == collection_id)
        if participant_id is not None:
            query = query.where(ContributionTransaction.participant_id == participant_id)
        return Decimal(await self.session.scalar(query))

    async def operation(self, collection_id, key):
        return await self.session.scalar(select(ContributionTransaction).where(
            ContributionTransaction.collection_id == collection_id, ContributionTransaction.operation_key == key,
        ))


def audit(session, actor_id, entity, entity_id, action, details=None, collection_id=None):
    session.add(AuditLog(actor_id=actor_id, entity=entity, entity_id=str(entity_id), action=action,
                         details=details or {}, collection_id=collection_id))
