from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from app.models import Role


def main_menu(role: Role):
    rows = [[InlineKeyboardButton(text='Главное меню', callback_data='menu:home')]]
    rows.append([InlineKeyboardButton(text='Уведомления', callback_data='notify:menu')])
    rows.append([InlineKeyboardButton(text='Сборы', callback_data='collect:list:open:0')])
    rows.append([InlineKeyboardButton(text='Вишлисты', callback_data='wish:directory:0')])
    rows.append([InlineKeyboardButton(text='Дни рождения', callback_data='ux:birthdays::0'),
                 InlineKeyboardButton(text='Календарь', callback_data='calendar:menu')])
    rows.append([InlineKeyboardButton(text='Сводки', callback_data='ux:summary::0'),
                 InlineKeyboardButton(text='Отчёты', callback_data='ux:reports::0')])
    if role in {Role.ADMIN, Role.MANAGER}:
        rows.append([InlineKeyboardButton(text='События', callback_data='ux:events::0')])
        rows.append([InlineKeyboardButton(text='Excel', callback_data='excel:menu')])
        rows.append([InlineKeyboardButton(text='Сотрудники', callback_data='emp:list:active:0')])
    if role == Role.ADMIN:
        rows.append([InlineKeyboardButton(text='Настройки', callback_data='ux:settings::0')])
        rows.append([InlineKeyboardButton(text='Управление доступом', callback_data='menu:access')])
    return InlineKeyboardMarkup(inline_keyboard=rows)
