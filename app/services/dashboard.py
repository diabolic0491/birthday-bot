"""Staff dashboard with admin-only operational metrics; no permissions expansion."""
from zoneinfo import ZoneInfo
from app.dates import format_date, next_birthday
from app.models import Role
from app.repositories.access import AccessRepository
from app.repositories.dashboard import DashboardRepository
from app.repositories.events import EventRepository
from app.services.access import AccessService
from app.services.reminders import ReminderService


class DashboardService:
    def __init__(self, session):
        self.session = session

    async def overview(self, actor_id, *, private):
        actor = await AccessService(AccessRepository(self.session)).require(
            actor_id, private=private, roles={Role.ADMIN, Role.MANAGER})
        settings = await ReminderService(self.session).repo.settings()
        now = await AccessRepository(self.session).now()
        today = now.astimezone(ZoneInfo(settings.timezone)).date()
        repo = DashboardRepository(self.session)
        counts = await repo.counts(admin=actor.role == Role.ADMIN)
        dates = [next_birthday(p.birth_day, p.birth_month, today, settings.leap_policy)
                 for p in await EventRepository(self.session).birthdays()]
        return dict(**counts, birthdays_7=sum(0 <= (d-today).days < 7 for d in dates),
                    birthdays_30=sum(0 <= (d-today).days < 30 for d in dates),
                    notification_errors=await repo.failures(now) if actor.role == Role.ADMIN else None,
                    local_date=today.isoformat(), display_date=format_date(today))
