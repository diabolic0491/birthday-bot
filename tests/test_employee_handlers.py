from tests.test_handlers import confirm_dialog
from datetime import date

import pytest
from aiogram.methods import AnswerCallbackQuery, EditMessageText, SendMessage

from app.employee_views import employee_card
from app.models import Role
from app.services.access import InvalidAction
from tests.test_access import register
from tests.test_employees import create
from tests.test_handlers import callback_update, message_update, sent_methods, telegram


@pytest.mark.parametrize('text', ['/employees', '/employee 1',
                                '/employee_add фамилия=Примеров; имя=Тест; др=01.01',
                                '/employee_edit 1 имя=Тест'])
@pytest.mark.parametrize('context', ['group', 'unknown', 'employee'])
async def test_employee_commands_reject_unprivileged_contexts(db, telegram, text, context):
    await register(db, 10002)
    bot, dispatcher = telegram
    await dispatcher.feed_update(bot, message_update(
        actor={'group': 10001, 'unknown': 99999, 'employee': 10002}[context],
        text=text, private=context != 'group',
    ))
    response = sent_methods(bot)[-1]
    assert 'Доступ запрещён' in response.text and response.reply_markup is None


@pytest.mark.parametrize('data', ['emp:list:active:0', 'emp:card:1', 'emp:add', 'emp:edit:1',
                                'emp:archive:1', 'emp:restore:1', 'emp:delete:1',
                                'emp:confirm:' + 'x' * 24, 'emp:cancel:' + 'x' * 24])
async def test_every_callback_rechecks_role(db, telegram, data):
    await register(db, 10002, Role.MANAGER)
    await db.call('change_user', 10001, 10002, private=True, role=Role.EMPLOYEE)
    bot, dispatcher = telegram
    await dispatcher.feed_update(bot, callback_update(actor=10002, data=data))
    response = sent_methods(bot)[-1]
    assert isinstance(response, AnswerCallbackQuery) and response.show_alert
    assert 'Доступ запрещён' in response.text


@pytest.mark.parametrize('private,inline', [(False, False), (True, True)])
async def test_employee_callbacks_reject_groups_and_inline(telegram, private, inline):
    bot, dispatcher = telegram
    await dispatcher.feed_update(bot, callback_update(data='emp:list:active:0', private=private, inline=inline))
    assert 'Доступ запрещён' in sent_methods(bot)[-1].text


async def test_employee_commands_and_card_date_format(db, telegram):
    bot, dispatcher = telegram
    text = ('/employee_add фамилия=Примеров; имя=Тест; др=29.02; отчество=Тестович; '
            'отдел=Отдел примеров; должность=Тестировщик; дата_приёма=01.01.2020; комментарий=Пример')
    await dispatcher.feed_update(bot, message_update(text=text))
    assert 'сохранена' in sent_methods(bot)[-1].text
    employees, total = await db.employees('search', 10001, private=True)
    assert total == 1
    employee_id = employees[0].id
    await dispatcher.feed_update(bot, message_update(text=f'/employee {employee_id}'))
    response = sent_methods(bot)[-1]
    assert 'год рождения не указан' in response.text and 'Тестович' in response.text
    await dispatcher.feed_update(bot, callback_update(data=f'ux:employee_more:{employee_id}:0'))
    assert '01.01.2020 (среда)' in sent_methods(bot)[-1].text
    assert 'Тестировщик' in sent_methods(bot)[-1].text
    await dispatcher.feed_update(bot, message_update(text=f'/employee_edit {employee_id} комментарий=; др=29.02.2024'))
    employee = await db.employees('get', 10001, employee_id, private=True)
    assert employee.comment is None and employee.birth_year == 2024
    await dispatcher.feed_update(bot, message_update(text='/employees active 1 пример'))
    assert 'Всего: 1' in sent_methods(bot)[-1].text


async def test_archive_and_restore_buttons(db, telegram):
    employee = await create(db)
    bot, dispatcher = telegram
    await dispatcher.feed_update(bot, callback_update(data=f'emp:archive:{employee.id}'))
    await confirm_dialog(bot, dispatcher, actor=10001)
    assert 'архивирован' in sent_methods(bot)[-1].text
    await dispatcher.feed_update(bot, callback_update(data='emp:list:archived:0'))
    assert 'Сотрудники: 1' in sent_methods(bot)[-1].text
    await dispatcher.feed_update(bot, callback_update(data=f'emp:restore:{employee.id}'))
    await confirm_dialog(bot, dispatcher, actor=10001)
    assert 'восстановлен' in sent_methods(bot)[-1].text


async def test_two_step_deletion_and_cancel(db, telegram):
    employee = await create(db)
    bot, dispatcher = telegram
    await dispatcher.feed_update(bot, callback_update(data=f'emp:delete:{employee.id}'))
    response = sent_methods(bot)[-1]
    assert isinstance(response, EditMessageText) and 'Удалить сотрудника' in response.text
    buttons = response.reply_markup.inline_keyboard[0]
    assert await db.employees('get', 10001, employee.id, private=True)
    await dispatcher.feed_update(bot, callback_update(data=buttons[1].callback_data))
    assert 'отменено' in sent_methods(bot)[-1].text
    await dispatcher.feed_update(bot, callback_update(data=buttons[0].callback_data))
    assert 'Действие недоступно' in sent_methods(bot)[-1].text
    await dispatcher.feed_update(bot, callback_update(data=f'emp:delete:{employee.id}'))
    response = sent_methods(bot)[-1]
    confirmation = response.reply_markup.inline_keyboard[0][0].callback_data
    await dispatcher.feed_update(bot, callback_update(data=confirmation))
    assert 'Сотрудник удалён' in sent_methods(bot)[-1].text
    with pytest.raises(InvalidAction):
        await db.employees('get', 10001, employee.id, private=True)


async def test_manager_has_no_delete_button_and_forged_delete_denied(db, telegram):
    await register(db, 10002, Role.MANAGER)
    employee = await create(db)
    bot, dispatcher = telegram
    await dispatcher.feed_update(bot, callback_update(actor=10002, data=f'emp:card:{employee.id}'))
    response = sent_methods(bot)[-1]
    assert not any('emp:delete:' in button.callback_data
                   for row in response.reply_markup.inline_keyboard for button in row)
    await dispatcher.feed_update(bot, callback_update(actor=10002, data=f'emp:delete:{employee.id}'))
    assert 'Доступ запрещён' in sent_methods(bot)[-1].text


@pytest.mark.parametrize('text', [
    '/employee_add имя=Тест; фамилия=Примеров; др=31.02',
    '/employee_add имя=Тест; имя=Другое; др=01.01',
    '/employee_add role=admin', '/employee_edit 1 is_active=true',
    '/employee_add имя=Тест; фамилия=Примеров; др=1.1',
    '/employee_add имя=Тест; фамилия=Примеров; др=01.01; дата_приёма=31.02.2020',
    '/employee abc', '/employees active 0',
])
async def test_bad_employee_input_no_partial_write(db, telegram, text):
    bot, dispatcher = telegram
    await dispatcher.feed_update(bot, message_update(text=text))
    assert 'Действие недоступно' in sent_methods(bot)[-1].text
    assert (await db.employees('search', 10001, private=True))[1] == 0


@pytest.mark.parametrize('data', ['emp:card:-1', 'emp:delete:999999', 'emp:confirm:1',
                                'emp:list:active:-1', 'emp:list:unknown:0', 'emp:archive:1:10001'])
async def test_forged_callback_ids_are_validated(telegram, data):
    bot, dispatcher = telegram
    await dispatcher.feed_update(bot, callback_update(data=data))
    assert 'Действие недоступно' in sent_methods(bot)[-1].text


async def test_deletion_confirmation_survives_router_restart(db, telegram):
    from aiogram import Dispatcher
    from app.handlers.access import build_router
    employee = await create(db)
    bot, dispatcher = telegram
    await dispatcher.feed_update(bot, callback_update(data=f'emp:delete:{employee.id}'))
    token = sent_methods(bot)[-1].reply_markup.inline_keyboard[0][0].callback_data
    fresh_dispatcher = Dispatcher()
    fresh_dispatcher.include_router(build_router(db.sessions, 'synthetic_test_bot'))
    await fresh_dispatcher.feed_update(bot, callback_update(data=token))
    assert 'Сотрудник удалён' in sent_methods(bot)[-1].text


async def test_missing_year_uses_next_occurrence_for_weekday(db):
    employee = await create(db, birth_day=1, birth_month=1)
    text = employee_card(employee, None, date(2026, 12, 31))
    assert '01.01.2027 (пятница)' in text and 'Через 1 дн.' in text
