from datetime import date
import calendar

WEEKDAYS = ('понедельник', 'вторник', 'среда', 'четверг', 'пятница', 'суббота', 'воскресенье')

def format_date(value: date) -> str:
    return f'{value:%d.%m.%Y} ({WEEKDAYS[value.weekday()]})'

def next_birthday(day: int, month: int, today: date, leap_policy: str = 'feb28') -> date:
    date(2000, month, day)
    if leap_policy not in ('feb28', 'mar1'):
        raise ValueError('Unknown leap policy')
    def occurrence(year: int) -> date:
        if (month, day) == (2, 29) and not calendar.isleap(year):
            return date(year, 2, 28) if leap_policy == 'feb28' else date(year, 3, 1)
        return date(year, month, day)
    candidate = occurrence(today.year)
    return candidate if candidate >= today else occurrence(today.year + 1)
