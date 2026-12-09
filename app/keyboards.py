from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from app.models import Role


def main_menu(role: Role):
    rows = [[InlineKeyboardButton(text='Главное меню', callback_data='menu:home')]]
    if role == Role.ADMIN:
        rows.append([InlineKeyboardButton(text='Управление доступом', callback_data='menu:access')])
    return InlineKeyboardMarkup(inline_keyboard=rows)
