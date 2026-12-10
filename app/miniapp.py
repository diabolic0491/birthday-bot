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
