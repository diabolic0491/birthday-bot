from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Employee, Invitation, Role, User
from app.repositories.collections import audit


class AccessRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def lock_changes(self):
        # Serialize access mutations, including last-admin checks and redemption.
        # Transaction scoped; released automatically on commit/rollback.
        await self.session.execute(text('SELECT pg_advisory_xact_lock(682194021)'))

    async def now(self):
        return await self.session.scalar(select(func.clock_timestamp()))

    async def user(self, telegram_id: int):
        return await self.session.scalar(
            select(User).where(User.telegram_id == telegram_id)
            .execution_options(populate_existing=True)
        )

    async def employee(self, employee_id: int):
        return await self.session.scalar(
            select(Employee).where(Employee.id == employee_id)
            .execution_options(populate_existing=True)
        )

    async def employee_user(self, employee_id: int):
        return await self.session.scalar(select(User).where(User.employee_id == employee_id))

    async def invitation(self, invitation_id: int):
        return await self.session.get(Invitation, invitation_id, populate_existing=True)

    async def invitation_by_digest(self, digest: str):
        return await self.session.scalar(
            select(Invitation).where(Invitation.token_digest == digest)
            .execution_options(populate_existing=True)
        )

    async def active_admin_count(self):
        return await self.session.scalar(
            select(func.count()).select_from(User)
            .outerjoin(Employee, Employee.id == User.employee_id)
            .where(User.role == Role.ADMIN, User.is_active.is_(True),
                   (User.employee_id.is_(None)) | Employee.is_active.is_(True))
        )

    async def bootstrap(self, telegram_ids: list[int]):
        await self.lock_changes()
        for telegram_id in sorted(set(telegram_ids)):
            created_id = await self.session.scalar(
                insert(User).values(telegram_id=telegram_id, role=Role.ADMIN, is_bootstrap=True)
                .on_conflict_do_nothing(index_elements=[User.telegram_id]).returning(User.id)
            )
            if created_id is not None:
                audit(self.session, None, 'user', created_id, 'bootstrapped')

    async def add(self, entity):
        self.session.add(entity)
        await self.session.flush()
        return entity
