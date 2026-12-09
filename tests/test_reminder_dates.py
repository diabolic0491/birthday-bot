from datetime import date
from types import SimpleNamespace

import pytest

from app.reminder_dates import birthday_occurrence, delivery_window, reminder_days


def test_calendar_offsets_cross_year():
    days = reminder_days(date(2027, 1, 1), [7, 3, 1, 0], False, {})
    assert set(days) == {date(2026, 12, 25), date(2026, 12, 29), date(2026, 12, 31), date(2027, 1, 1)}


def test_weekend_extra_merges_with_regular_reminder():
    days = reminder_days(date(2026, 12, 12), [7, 3, 1, 0], True, {})
    assert days[date(2026, 12, 11)] == ['1', 'workday']
    assert len(days) == 4


def test_holiday_chain_and_manual_working_weekend():
    birthday = date(2027, 1, 3)
    calendar = {date(2027, 1, 1): False, date(2026, 12, 31): False}
    assert reminder_days(birthday, [], True, calendar) == {date(2026, 12, 30): ['workday']}
    calendar[date(2027, 1, 2)] = True
    assert reminder_days(birthday, [], True, calendar) == {date(2027, 1, 2): ['workday']}
    calendar[birthday] = True
    assert reminder_days(birthday, [], True, calendar) == {}


@pytest.mark.parametrize('policy,expected', [('feb28', date(2027, 2, 28)), ('mar1', date(2027, 3, 1))])
def test_leap_birthday_policy(policy, expected):
    employee = SimpleNamespace(birth_day=29, birth_month=2)
    assert birthday_occurrence(employee, 2027, policy) == expected
    assert birthday_occurrence(employee, 2028, policy) == date(2028, 2, 29)


def test_delivery_window_is_minsk_nine_until_next_local_midnight():
    settings = SimpleNamespace(timezone='Europe/Minsk', send_hour=9, send_minute=0)
    due, expires = delivery_window(date(2026, 12, 9), settings)
    assert due.isoformat() == '2026-12-09T06:00:00+00:00'
    assert expires.isoformat() == '2026-12-09T21:00:00+00:00'


def test_employee_card_uses_selected_leap_policy():
    from app.employee_views import employee_card
    employee = SimpleNamespace(id=1, first_name='Тест', last_name='Примеров', patronymic=None,
                               birth_day=29, birth_month=2, birth_year=None, is_active=True,
                               department=None, position=None, hired_on=None, comment=None)
    text = employee_card(employee, None, date(2027, 1, 1), 'mar1')
    assert '01.03.2027 (понедельник)' in text and '1 марта' in text
