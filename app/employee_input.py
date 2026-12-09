"""Parse the explicit, Russian key=value command format without accepting ORM fields."""
import re
from datetime import datetime

from app.services.access import InvalidAction


NAMES = {'имя': 'first_name', 'фамилия': 'last_name', 'отчество': 'patronymic',
         'отдел': 'department', 'должность': 'position', 'комментарий': 'comment',
         'дата_приёма': 'hired_on', 'telegram_id': 'telegram_id', 'др': 'birthday'}


def parse_employee_data(text):
    data = {}
    seen = set()
    for part in text.split(';'):
        key, separator, value = part.strip().partition('=')
        key, value = key.strip().lower(), value.strip()
        if not separator or key not in NAMES or key in seen:
            raise InvalidAction
        seen.add(key)
        field = NAMES[key]
        if field == 'birthday':
            if not re.fullmatch(r'\d{2}\.\d{2}(\.\d{4})?', value):
                raise InvalidAction
            parts = value.split('.')
            day, month = int(parts[0]), int(parts[1])
            year = int(parts[2]) if len(parts) == 3 else None
            # Service validates the complete calendar date, including leap years.
            data.update(birth_day=day, birth_month=month, birth_year=year)
        elif field == 'hired_on':
            if value and not re.fullmatch(r'\d{2}\.\d{2}\.\d{4}', value):
                raise InvalidAction
            data[field] = datetime.strptime(value, '%d.%m.%Y').date() if value else None
        elif field == 'telegram_id':
            data[field] = int(value) if value else None
        else:
            data[field] = value or None
    return data
