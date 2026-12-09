from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from app.dates import next_birthday


def reminder_days(occurrence: date, intervals, extra_workday: bool, calendar: dict[date, bool]):
    result = {}
    for offset in intervals:
        day = occurrence - timedelta(days=offset)
        result.setdefault(day, []).append(str(offset))
    if extra_workday and not calendar.get(occurrence, occurrence.weekday() < 5):
        day = occurrence - timedelta(days=1)
        while not calendar.get(day, day.weekday() < 5):
            day -= timedelta(days=1)
        result.setdefault(day, []).append('workday')
    return {day: sorted(set(reasons)) for day, reasons in result.items()}


def birthday_occurrence(employee, year, policy):
    return next_birthday(employee.birth_day, employee.birth_month, date(year, 1, 1), policy)


def delivery_window(day, settings):
    zone = ZoneInfo(settings.timezone)
    due = datetime.combine(day, time(settings.send_hour, settings.send_minute), zone)
    expiry = datetime.combine(day + timedelta(days=1), time.min, zone)
    return due.astimezone(timezone.utc), expiry.astimezone(timezone.utc)
