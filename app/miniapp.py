"""Private chat entry. Invalid configuration leaves the existing chat UI available."""
from urllib.parse import urlsplit
from aiogram.types import MenuButtonWebApp, WebAppInfo


def launch_url(settings):
    if not settings.miniapp_enabled:
        return None
    try:
        parsed=urlsplit(settings.miniapp_url)
        if (parsed.scheme!='https' or not parsed.hostname or parsed.username or parsed.password
                or parsed.query or parsed.fragment or parsed.port not in (None,443)
                or any(c.isspace() for c in settings.miniapp_url)):
            return None
    except ValueError:
        return None
    return settings.miniapp_url


async def configure_menu(bot,settings):
    url=launch_url(settings)
    if url:
        await bot.set_chat_menu_button(menu_button=MenuButtonWebApp(text='Открыть приложение',web_app=WebAppInfo(url=url)))


def notification_keyboard(markup,url):
    """Navigation contains only an object ID; API always rechecks permissions."""
    import re
    from aiogram.types import InlineKeyboardMarkup,InlineKeyboardButton
    rows=[list(row) for row in markup.inline_keyboard] if markup else []
    route='/staff/calendar'
    for row in rows:
        for button in row:
            match=re.fullmatch(r'emp:card:([1-9][0-9]{0,9})',button.callback_data or '')
            if match and int(match[1])<2**31:
                route='/staff/employees/'+match[1]
    rows.append([InlineKeyboardButton(text='Открыть приложение',web_app=WebAppInfo(url=url.rstrip('/')+'/#'+route))])
    return InlineKeyboardMarkup(inline_keyboard=rows)
