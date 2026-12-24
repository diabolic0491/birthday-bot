"""Read-only annual birthday directory; never returns staff-card identifiers or fields."""
from zoneinfo import ZoneInfo

from app.dates import next_birthday
from app.models import Role
from app.repositories.access import AccessRepository
from app.repositories.events import EventRepository
from app.services.access import AccessDenied, AccessService, InvalidAction
from app.services.reminders import ReminderService

PAGE_SIZE = 8


def ordered_birthdays(people, today, policy):
    """Exactly one upcoming occurrence per active employee, including leap-day birthdays."""
    return sorted(((next_birthday(p.birth_day, p.birth_month, today, policy), p) for p in people),
                  key=lambda item: (item[0], item[1].last_name, item[1].first_name, item[1].id))


class BirthdayDirectory:
    def __init__(self, session):
        self.session = session

    async def view(self, actor_id, *, private, page=0):
        actor = await AccessService(AccessRepository(self.session)).require(actor_id, private=private)
        if actor.role == Role.EMPLOYEE and actor.employee_id is None:
            raise AccessDenied
        if type(page) is not int or not 0 <= page <= 10000:
            raise InvalidAction
        reminders = ReminderService(self.session)
        settings = await reminders.repo.settings()
        today = (await reminders.access_repo.now()).astimezone(ZoneInfo(settings.timezone)).date()
        people = await EventRepository(self.session).birthdays()
        ordered = ordered_birthdays(people, today, settings.leap_policy)
        start = page * PAGE_SIZE
        return dict(items=[dict(first_name=p.first_name, last_name=p.last_name,
                                birth_day=p.birth_day, birth_month=p.birth_month)
                           for _, p in ordered[start:start + PAGE_SIZE]],
                    page=page, has_more=start + PAGE_SIZE < len(ordered))
