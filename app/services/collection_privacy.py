from sqlalchemy import exists, or_, select
from sqlalchemy.dialects.postgresql import insert

from app.models import Collection, CollectionHiddenUser, Employee, Role, User
from app.repositories.collections import audit
from app.services.access import InvalidAction


async def choose_responsible(session, beneficiary_id, hidden_ids=(), preferred=None):
    candidates = list(await session.scalars(select(User).outerjoin(Employee, Employee.id == User.employee_id).where(
        User.is_active.is_(True), User.role.in_([Role.ADMIN, Role.MANAGER]),
        or_(User.employee_id.is_(None), Employee.is_active.is_(True)),
    ).order_by(User.id)))
    candidates = [user for user in candidates if user.id not in hidden_ids and
                  (beneficiary_id is None or user.employee_id != beneficiary_id)]
    if preferred is not None:
        match = next((user for user in candidates if user.id == preferred), None)
        if match is not None:
            return match.id
    if not candidates:
        raise InvalidAction
    return candidates[0].id


async def bind_beneficiary_identity(session, employee_id, user_id):
    """Never remove a birthday user's deny record, even after unlinking an account."""
    collections = list(await session.scalars(select(Collection).where(Collection.beneficiary_id == employee_id)))
    for collection in collections:
        await session.execute(insert(CollectionHiddenUser).values(collection_id=collection.id, user_id=user_id)
                              .on_conflict_do_nothing())
        if collection.responsible_id == user_id:
            hidden = list(await session.scalars(select(CollectionHiddenUser.user_id).where(
                CollectionHiddenUser.collection_id == collection.id)))
            replacement = await choose_responsible(session, employee_id, hidden)
            collection.responsible_id = replacement
            audit(session, user_id, 'collection', collection.id, 'responsible_reassigned',
                  {'responsible_id': replacement}, collection.id)
