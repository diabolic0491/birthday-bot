from types import SimpleNamespace
from unittest.mock import AsyncMock
import pytest
from app.miniapp import launch_url,configure_menu
from app.keyboards import main_menu
from app.models import Role

@pytest.mark.parametrize('url',['http://example.invalid','https://user:pass@example.invalid','https://example.invalid/?token=x','https://example.invalid/#x','https://example.invalid:8000','https://example.invalid/ x','invalid'])
def test_invalid_url_keeps_chat_only(url):
    assert launch_url(SimpleNamespace(miniapp_enabled=True,miniapp_url=url)) is None

async def test_entry_once_and_disabled_no_network():
    bot=AsyncMock()
    settings=SimpleNamespace(miniapp_enabled=False,miniapp_url='https://example.invalid')
    await configure_menu(bot,settings)
    bot.set_chat_menu_button.assert_not_called()
    settings.miniapp_enabled=True
    await configure_menu(bot,settings)
    bot.set_chat_menu_button.assert_awaited_once()
    menu=main_menu(Role.EMPLOYEE,launch_url(settings))
    assert menu.inline_keyboard[0][0].web_app.url=='https://example.invalid'
    assert menu.inline_keyboard[1][0].callback_data=='wish:own'

async def test_notification_deep_link_preserves_callbacks_and_one_scheduler_sender():
    from app.miniapp import notification_keyboard
    from app.scheduler import NotificationScheduler
    from aiogram.types import InlineKeyboardMarkup,InlineKeyboardButton
    original=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text='Карточка',callback_data='emp:card:12')]])
    bot=AsyncMock()
    scheduler=NotificationScheduler(None,bot,'https://example.invalid')
    await scheduler.send(10001,'Синтетическое уведомление',original)
    actual=bot.send_message.call_args.kwargs['reply_markup']
    assert actual.inline_keyboard[0][0].callback_data=='emp:card:12'
    assert actual.inline_keyboard[1][0].web_app.url=='https://example.invalid/#/staff/employees/12'
    assert len(original.inline_keyboard)==1
    bad=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text='Кнопка',callback_data='emp:card:9999999999999999')]])
    assert notification_keyboard(bad,'https://example.invalid').inline_keyboard[-1][0].web_app.url.endswith('#/staff/calendar')
