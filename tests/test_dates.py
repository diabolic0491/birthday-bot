from datetime import date
import pytest
from app.dates import format_date, next_birthday

def test_weekday():
    assert format_date(date(2026, 12, 16)) == '16.12.2026 (среда)'

def test_new_year():
    assert next_birthday(1, 1, date(2026, 12, 29)) == date(2027, 1, 1)

def test_today():
    assert next_birthday(9, 12, date(2026, 12, 9)) == date(2026, 12, 9)

@pytest.mark.parametrize('policy,expected', [('feb28', date(2027, 2, 28)), ('mar1', date(2027, 3, 1))])
def test_leap(policy, expected):
    assert next_birthday(29, 2, date(2027, 1, 1), policy) == expected

def test_invalid():
    with pytest.raises(ValueError):
        next_birthday(31, 2, date(2026, 1, 1))
