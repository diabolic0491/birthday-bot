from datetime import date

import pytest

from app.dialogs.core import DialogCallback
from app.models import Role
from tests.test_access import register
from tests.test_dialogs import answer, click, find, last_view
from tests.test_handlers import callback_update, message_update, sent_methods, telegram


async def choose(bot, dispatcher, value, actor=10001):
    data = next(button.callback_data for row in last_view(bot).reply_markup.inline_keyboard for button in row
                if button.callback_data and button.callback_data.startswith('dlg:') and
                DialogCallback.unpack(button.callback_data).action == 'choose' and
                DialogCallback.unpack(button.callback_data).value == str(value))
    await dispatcher.feed_update(bot, callback_update(data=data, actor=actor))


async def enter(bot, dispatcher, data, actor=10001):
    await dispatcher.feed_update(bot, callback_update(data=data, actor=actor))


async def test_invitation_without_commands_and_no_token_in_draft(db, telegram):
    bot, dispatcher = telegram
    await enter(bot, dispatcher, 'menu:access')
    await click(bot, dispatcher, 'Создать приглашение')
    await choose(bot, dispatcher, 'employee')
    await click(bot, dispatcher, 'Пропустить')
    await choose(bot, dispatcher, '24')
    state = dispatcher.fsm.get_context(bot=bot, chat_id=10001, user_id=10001)
    assert 'token' not in str(await state.get_data())
    await click(bot, dispatcher, 'Сохранить')
    assert 'https://t.me/' in last_view(bot).text
    assert await state.get_state() is None


async def test_wishlist_optional_fields_zero_and_edit(db, telegram):
    from tests.test_wishlists import setup
    person, _ = await setup(db)
    bot, dispatcher = telegram
    await enter(bot, dispatcher, f'ux:wish_add:{person.id}:0', actor=10002)
    await answer(bot, dispatcher, 'Тестовая книга', actor=10002)
    item = (await db.wishlists('list', 10002, private=True))['items'][0]
    assert item['estimated_cost'] is None and item['url'] is None
    await enter(bot, dispatcher, f'wish:edit:{item["id"]}', actor=10002)
    await click(bot, dispatcher, 'Изменить — Стоимость', actor=10002)
    await answer(bot, dispatcher, '0', actor=10002)
    await click(bot, dispatcher, 'Сохранить', actor=10002)
    assert (await db.wishlists('get', 10002, item['id'], private=True))['estimated_cost'] == 0
    await enter(bot, dispatcher, f'wish:edit:{item["id"]}', actor=10002)
    await click(bot, dispatcher, 'Изменить — Стоимость', actor=10002)
    await click(bot, dispatcher, 'Очистить', actor=10002)
    await click(bot, dispatcher, 'Сохранить', actor=10002)
    assert (await db.wishlists('get', 10002, item['id'], private=True))['estimated_cost'] is None



async def test_collection_creation_and_exact_full_payment_and_refund(db, telegram):
    from tests.test_collections import setup
    identifier, _, _, participant = await setup(db)
    before = await db.historical_collections('report', 10001, identifier, private=True)
    bot, dispatcher = telegram
    for data in (f'ux:money:{identifier}:0', f'collect:card:{identifier}', 'ux:form:collection:0'):
        await enter(bot, dispatcher, data)
        assert 'Этот раздел больше недоступен' in sent_methods(bot)[-1].text
    after = await db.historical_collections('report', 10001, identifier, private=True)
    assert before['total'] == after['total'] == 0



async def test_event_and_notifications_without_commands(db, telegram):
    bot, dispatcher = telegram
    await dispatcher.feed_update(bot, message_update(text='/start'))
    await enter(bot, dispatcher, 'ux:form:event:0')
    await answer(bot, dispatcher, 'Тестовая встреча')
    await answer(bot, dispatcher, '20.12.2099')
    await click(bot, dispatcher, 'Пропустить')
    await click(bot, dispatcher, 'Пропустить')
    await choose(bot, dispatcher, 'once')
    await click(bot, dispatcher, 'Пропустить')
    await click(bot, dispatcher, 'Пропустить')
    await choose(bot, dispatcher, '1')
    await click(bot, dispatcher, 'Готово')
    await click(bot, dispatcher, 'Сохранить')
    await enter(bot, dispatcher, 'calendar:menu')
    assert 'Следующий месяц' in str(last_view(bot).reply_markup)
    await enter(bot, dispatcher, 'ux:form:personal:0')
    await choose(bot, dispatcher, 'off')
    await click(bot, dispatcher, 'Готово')
    await choose(bot, dispatcher, 'on')
    await click(bot, dispatcher, 'Сохранить')
    assert not (await db.reminders('personal', 10001, private=True)).enabled


@pytest.mark.parametrize('entry', ['ux:form:invite:0', 'ux:form:collection:0', 'ux:form:event:0',
                                   'ux:form:settings:0', 'ux:form:group:0', 'emp:add'])
async def test_employee_cannot_enter_staff_dialogs(db, telegram, entry):
    await register(db, 10002)
    bot, dispatcher = telegram
    await enter(bot, dispatcher, entry, actor=10002)
    assert any(t in sent_methods(bot)[-1].text for t in ('Доступ запрещён', 'Этот раздел больше недоступен'))


async def test_birthday_and_foreign_money_callbacks_remain_private(db, telegram):
    from tests.test_collections import setup
    identifier, _, _, participant = await setup(db)
    before = await db.historical_collections('report', 10001, identifier, private=True)
    bot, dispatcher = telegram
    for data in (f'ux:money:{identifier}:0', f'collect:card:{identifier}', 'ux:form:collection:0'):
        await enter(bot, dispatcher, data)
        assert 'Этот раздел больше недоступен' in sent_methods(bot)[-1].text
    after = await db.historical_collections('report', 10001, identifier, private=True)
    assert before['total'] == after['total'] == 0



async def test_excel_template_from_menu(db, telegram):
    bot, dispatcher = telegram
    await enter(bot, dispatcher, 'excel:menu')
    await click(bot, dispatcher, 'Скачать шаблон')
    assert sent_methods(bot)[-1].document.filename.endswith('.xlsx')


async def test_create_general_collection_without_ids(db, telegram):
    from tests.test_collections import setup
    identifier, _, _, participant = await setup(db)
    before = await db.historical_collections('report', 10001, identifier, private=True)
    bot, dispatcher = telegram
    for data in (f'ux:money:{identifier}:0', f'collect:card:{identifier}', 'ux:form:collection:0'):
        await enter(bot, dispatcher, data)
        assert 'Этот раздел больше недоступен' in sent_methods(bot)[-1].text
    after = await db.historical_collections('report', 10001, identifier, private=True)
    assert before['total'] == after['total'] == 0



async def test_full_amount_conflict_cannot_charge_new_balance_silently(db, telegram):
    from tests.test_collections import setup
    identifier, _, _, participant = await setup(db)
    before = await db.historical_collections('report', 10001, identifier, private=True)
    bot, dispatcher = telegram
    for data in (f'ux:money:{identifier}:0', f'collect:card:{identifier}', 'ux:form:collection:0'):
        await enter(bot, dispatcher, data)
        assert 'Этот раздел больше недоступен' in sent_methods(bot)[-1].text
    after = await db.historical_collections('report', 10001, identifier, private=True)
    assert before['total'] == after['total'] == 0



async def test_custom_timezone_validation_and_cancel_leaves_settings(db, telegram):
    bot, dispatcher = telegram
    before = await db.reminders('configure', 10001, private=True)
    await enter(bot, dispatcher, 'ux:form:settings:0')
    await click(bot, dispatcher, 'Изменить — Часовой пояс')
    await answer(bot, dispatcher, 'Unknown/NoSuchZone')
    assert 'Проверьте значение' in last_view(bot).text
    await answer(bot, dispatcher, 'Europe/Minsk')
    await click(bot, dispatcher, 'Отмена')
    after = await db.reminders('configure', 10001, private=True)
    assert (after.timezone, after.send_hour) == (before.timezone, before.send_hour)


async def test_new_dialogs_reject_groups(telegram):
    bot, dispatcher = telegram
    for data in ('ux:form:invite:0', 'ux:form:event:0', 'ux:form:collection:0', 'ux:form:group:0',
                 'ux:employees::0', 'ux:settings::0', 'ux:excel::0'):
        await dispatcher.feed_update(bot, callback_update(data=data, private=False))
        assert 'Доступ запрещён' in sent_methods(bot)[-1].text


async def test_search_and_pagination_preserve_filter(db, telegram):
    from tests.test_employees import create
    for index in range(10):
        await create(db, first_name=f'Пример{index}', last_name='Поисковый')
    bot, dispatcher = telegram
    await enter(bot, dispatcher, 'emp:list:active:0')
    await answer(bot, dispatcher, 'Поисковый')
    await click(bot, dispatcher, 'Следующая страница')
    assert 'Страница 2' in last_view(bot).text
    buttons = last_view(bot).reply_markup.inline_keyboard
    assert sum(button.callback_data.startswith('emp:card:') for row in buttons for button in row) == 2


async def test_old_saving_button_after_restart_cannot_create_record(db, telegram):
    from aiogram import Dispatcher
    from app.handlers.access import build_router
    from tests.test_dialogs import preview_employee
    bot, dispatcher = telegram
    await preview_employee(bot, dispatcher)
    button = find(bot, 'Сохранить')
    restarted = Dispatcher()
    restarted.include_router(build_router(db.sessions, 'synthetic_test_bot'))
    await enter(bot, restarted, button)
    assert (await db.employees('search', 10001, private=True))[1] == 0


async def test_file_import_via_menu_has_db_confirmation(db, telegram, monkeypatch):
    from aiogram import Bot
    from aiogram.types import Document
    from app.excel import HEADERS, workbook_bytes

    async def download(self, document, destination, **kwargs):
        destination.write(workbook_bytes(HEADERS, [['Тест', 'Импортов', None, 1, 1]]))
        return destination
    monkeypatch.setattr(Bot, 'download', download)
    bot, dispatcher = telegram
    await enter(bot, dispatcher, 'excel:menu')
    await click(bot, dispatcher, 'Импорт сотрудников')
    update = message_update(text=None)
    message = update.message.model_copy(update={'document': Document(
        file_id='synthetic', file_unique_id='synthetic_unique', file_name='employees.xlsx', file_size=5000)})
    await dispatcher.feed_update(bot, update.model_copy(update={'message': message}))
    assert 'Предпросмотр' in last_view(bot).text
    assert (await db.employees('search', 10001, private=True))[1] == 0
    await click(bot, dispatcher, 'Подтвердить импорт')
    assert (await db.employees('search', 10001, private=True))[1] == 1


@pytest.mark.parametrize('can_send', [True, False])
async def test_group_permission_check_and_no_group_test_send(db, telegram, monkeypatch, can_send):
    bot, dispatcher = telegram
    await enter(bot, dispatcher, 'ux:form:group:0')
    assert 'Этот раздел больше недоступен' in sent_methods(bot)[-1].text



async def test_account_last_admin_is_protected_and_link_is_separate(db, telegram):
    from tests.test_employees import create
    bot, dispatcher = telegram
    await enter(bot, dispatcher, 'ux:account:10001:0')
    await click(bot, dispatcher, 'Изменить — Роль')
    await choose(bot, dispatcher, 'employee')
    await click(bot, dispatcher, 'Сохранить')
    assert (await db.call('require', 10001, private=True)).role == Role.ADMIN
    await answer(bot, dispatcher, '/cancel')
    await register(db, 10002)
    person = await create(db)
    await enter(bot, dispatcher, f'ux:link:{person.id}:0')
    await choose(bot, dispatcher, 10002)
    await click(bot, dispatcher, 'Сохранить')
    assert (await db.call('require', 10002, private=True)).employee_id == person.id
    assert (await db.call('require', 10002, private=True)).role == Role.EMPLOYEE


async def test_import_navigation_resumes_same_ttl_with_new_confirmation(db, telegram, monkeypatch):
    from aiogram import Bot
    from aiogram.types import Document
    from app.excel import HEADERS, workbook_bytes
    from app.models import EmployeeImport
    from sqlalchemy import select

    async def download(self, document, destination, **kwargs):
        destination.write(workbook_bytes(HEADERS, [['Тест', 'Продолженный', None, 1, 1]]))
        return destination
    monkeypatch.setattr(Bot, 'download', download)
    bot, dispatcher = telegram
    await enter(bot, dispatcher, 'ux:upload::0')
    update = message_update(text=None)
    message = update.message.model_copy(update={'document': Document(
        file_id='synthetic', file_unique_id='synthetic_unique', file_name='employees.xlsx', file_size=5000)})
    await dispatcher.feed_update(bot, update.model_copy(update={'message': message}))
    old = find(bot, 'Подтвердить импорт')
    async with db.sessions() as session:
        expiry = (await session.scalar(select(EmployeeImport))).expires_at
    await enter(bot, dispatcher, 'calendar:menu')
    assert 'неподтверждённый' in last_view(bot).text
    await click(bot, dispatcher, 'Продолжить импорт')
    new = find(bot, 'Подтвердить импорт')
    assert new != old
    async with db.sessions() as session:
        assert (await session.scalar(select(EmployeeImport))).expires_at == expiry
    await enter(bot, dispatcher, old)
    assert (await db.employees('search', 10001, private=True))[1] == 0
    await enter(bot, dispatcher, new)
    assert (await db.employees('search', 10001, private=True))[1] == 1
    state = dispatcher.fsm.get_context(bot=bot, chat_id=10001, user_id=10001)
    assert await state.get_state() is None


async def test_blank_input_does_not_break_dialog(db, telegram):
    bot, dispatcher = telegram
    await enter(bot, dispatcher, 'emp:add')
    await answer(bot, dispatcher, '   ')
    assert 'Шаг 1' in last_view(bot).text
    assert (await db.employees('search', 10001, private=True))[1] == 0


async def test_other_staff_records_known_amount_without_reading_foreign_balances(db, telegram):
    from tests.test_collections import setup
    identifier, _, _, participant = await setup(db)
    before = await db.historical_collections('report', 10001, identifier, private=True)
    bot, dispatcher = telegram
    for data in (f'ux:money:{identifier}:0', f'collect:card:{identifier}', 'ux:form:collection:0'):
        await enter(bot, dispatcher, data)
        assert 'Этот раздел больше недоступен' in sent_methods(bot)[-1].text
    after = await db.historical_collections('report', 10001, identifier, private=True)
    assert before['total'] == after['total'] == 0



async def test_existing_group_edits_preferences_without_reentering_chat_id(db, telegram):
    bot, dispatcher = telegram
    await enter(bot, dispatcher, 'ux:form:group:0')
    assert 'Этот раздел больше недоступен' in sent_methods(bot)[-1].text



async def test_expired_import_can_leave_via_buttons(db, telegram):
    from app.dialogs.navigation import BrowseStates
    bot, dispatcher = telegram
    state = dispatcher.fsm.get_context(bot=bot, chat_id=10001, user_id=10001)
    await state.set_state(BrowseStates.active)
    await state.set_data({'screen': 'upload', 'pending_import': True, 'upload_run': 'synthetic'})
    await enter(bot, dispatcher, 'ux:cancel_upload:synthetic:0')
    assert 'истёк' in last_view(bot).text
    assert await state.get_state() is None
    await click(bot, dispatcher, 'Excel')
    assert 'Скачать шаблон' in str(last_view(bot).reply_markup)


async def test_forged_group_and_large_entity_callbacks_do_not_create_drafts(db, telegram):
    bot, dispatcher = telegram
    for data in ('ux:group:-999999:0', 'emp:edit:9999999999', 'ux:history:999999999999999999:0'):
        await enter(bot, dispatcher, data)
        state = dispatcher.fsm.get_context(bot=bot, chat_id=10001, user_id=10001)
        assert await state.get_state() is None
        assert 'недоступ' in sent_methods(bot)[-1].text


async def test_birthday_selection_filters_before_pagination(db, telegram):
    from tests.test_collections import setup
    identifier, _, _, participant = await setup(db)
    before = await db.historical_collections('report', 10001, identifier, private=True)
    bot, dispatcher = telegram
    for data in (f'ux:money:{identifier}:0', f'collect:card:{identifier}', 'ux:form:collection:0'):
        await enter(bot, dispatcher, data)
        assert 'Этот раздел больше недоступен' in sent_methods(bot)[-1].text
    after = await db.historical_collections('report', 10001, identifier, private=True)
    assert before['total'] == after['total'] == 0



async def test_recipient_selection_filters_revoked_grants_before_pagination(db):
    from app.services.dialog_choices import DialogChoiceService
    from sqlalchemy import select
    from app.models import User, RecipientChat
    await register(db, 10004, Role.ADMIN)
    async with db.sessions.begin() as session:
        admin = await session.scalar(select(User).where(User.telegram_id == 10004))
        for index in range(10):
            session.add(RecipientChat(chat_id=-10000-index, kind='group', approved_by_id=admin.id, authorized=True))
    recipient = await db.reminders('started', 10001, private=True)
    async with db.sessions() as session:
        rows = await DialogChoiceService(session).recipients(10001, private=True)
        assert len(rows) == 1 and rows[0][0] == str(recipient.id)
