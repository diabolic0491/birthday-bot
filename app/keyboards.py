from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo
from app.models import Role


def main_menu(role: Role, miniapp_url=None):
    def b(text, data):
        return InlineKeyboardButton(text=text, callback_data=data)
    if role == Role.EMPLOYEE:
        rows = [[b('🎁 Мои пожелания', 'wish:own')], [b('👤 Мой профиль', 'ux:profile::0')], [b('Дни рождения', 'ux:birthdays_public::0')]]
    else:
        rows = [[b('Дни рождения', 'ux:birthdays_year::0'), b('Сотрудники', 'emp:list:active:0')],
                [b('Календарь', 'calendar:menu'), b('Настройки', 'ux:settings::0')]]
    if miniapp_url:
        rows.insert(0,[InlineKeyboardButton(text='Открыть приложение',web_app=WebAppInfo(url=miniapp_url))])
    return InlineKeyboardMarkup(inline_keyboard=rows)
