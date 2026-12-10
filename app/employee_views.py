from datetime import date

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from app.dates import format_date, next_birthday
from app.models import Role
from app.services.employees import PAGE_SIZE


def button(text, data):
    return InlineKeyboardButton(text=text, callback_data=data)


def employee_card(employee, telegram_id, today: date, leap_policy='feb28'):
    full_name = ' '.join(filter(None, [employee.last_name, employee.first_name, employee.patronymic]))
    if employee.birth_year is None:
        birthday = next_birthday(employee.birth_day, employee.birth_month, today, leap_policy)
        birthday_text = f'{format_date(birthday)} — ближайшее, год рождения не указан'
        if (employee.birth_day, employee.birth_month) == (29, 2):
            birthday_text += ('; для 29 февраля в невисокосный год используется '
                              + ('28 февраля' if leap_policy == 'feb28' else '1 марта'))
    else:
        birthday_text = format_date(date(employee.birth_year, employee.birth_month, employee.birth_day))
    return (
        f'Сотрудник №{employee.id}: {full_name}\n'
        f'Статус: {"активен" if employee.is_active else "архив"}\n'
        f'День рождения: {birthday_text}\n'
        f'Отдел: {employee.department or "—"}\n'
        f'Должность: {employee.position or "—"}\n'
        f'Telegram ID: {telegram_id or "—"}\n'
        f'Дата приёма: {format_date(employee.hired_on) if employee.hired_on else "—"}\n'
        f'Комментарий: {employee.comment or "—"}'
    )


def card_keyboard(employee, role):
    rows = [[button('Редактировать', f'emp:edit:{employee.id}')]]
    action, label = ('archive', 'В архив') if employee.is_active else ('restore', 'Восстановить')
    rows.append([button(label, f'emp:{action}:{employee.id}')])
    if role == Role.ADMIN:
        rows.append([button('Привязать аккаунт', f'ux:link:{employee.id}:0'),
                     button('Пригласить сотрудника', f'ux:invite:{employee.id}:0')])
        rows.append([button('Удалить…', f'emp:delete:{employee.id}')])
    rows.append([button('Список сотрудников', 'emp:list:active:0')])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def list_view(employees, total, status, page, query):
    labels = {'active': 'Активные сотрудники', 'archived': 'Архив', 'all': 'Все сотрудники'}
    lines = [f'{labels[status]}. Всего: {total}. Страница {page + 1}.']
    if query:
        lines.append(f'Поиск: {query}')
    rows = []
    for employee in employees:
        label = f'№{employee.id} {employee.last_name} {employee.first_name}'
        lines.append(label)
        rows.append([button(label[:60], f'emp:card:{employee.id}')])
    if not employees:
        lines.append('Сотрудники не найдены.')
    navigation = []
    for target, label in [(page - 1, 'Назад'), (page + 1, 'Далее')]:
        if target >= 0 and target * PAGE_SIZE < total:
            if query:
                lines.append(f'{label}: /employees {status} {target + 1} {query}')
            else:
                navigation.append(button(label, f'emp:list:{status}:{target}'))
    if navigation:
        rows.append(navigation)
    rows.extend([
        [button('Активные', 'emp:list:active:0'), button('Архив', 'emp:list:archived:0')],
        [button('Добавить сотрудника', 'emp:add')],
    ])
    return '\n'.join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


def deletion_keyboard(token):
    return InlineKeyboardMarkup(inline_keyboard=[[
        button('Подтвердить удаление', f'emp:confirm:{token}'),
        button('Отмена', f'emp:cancel:{token}'),
    ]])
