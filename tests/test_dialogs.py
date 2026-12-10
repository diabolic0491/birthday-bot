import asyncio
import time

import pytest

from app.models import Role
from tests.test_access import register
from tests.test_handlers import callback_update, message_update, sent_methods, telegram


def last_view(bot):
    return next(method for method in reversed(sent_methods(bot)) if getattr(method, 'reply_markup', None))


def find(bot, text):
    return next(button.callback_data for row in last_view(bot).reply_markup.inline_keyboard
                for button in row if text in button.text)


async def click(bot, dispatcher, text, actor=10001):
    await dispatcher.feed_update(bot, callback_update(data=find(bot, text), actor=actor))


async def answer(bot, dispatcher, text, actor=10001):
    await dispatcher.feed_update(bot, message_update(actor=actor, text=text))


async def preview_employee(bot, dispatcher):
    await dispatcher.feed_update(bot, callback_update(data='emp:add'))
    await answer(bot, dispatcher, 'Примеров')
    await answer(bot, dispatcher, 'Тест')
    await click(bot, dispatcher, 'Пропустить')
    await answer(bot, dispatcher, '29.02')
    for _ in range(4):
        await click(bot, dispatcher, 'Пропустить')


async def test_employee_creation_preview_and_double_click(db, telegram):
    bot, dispatcher = telegram
    await preview_employee(bot, dispatcher)
    assert 'Проверьте карточку' in last_view(bot).text
    assert (await db.employees('search', 10001, private=True))[1] == 0
    data = find(bot, 'Сохранить')
    await asyncio.gather(*[dispatcher.feed_update(bot, callback_update(data=data)) for _ in range(2)])
    employees, total = await db.employees('search', 10001, private=True)
    assert total == 1 and employees[0].birth_year is None
    assert employees[0].patronymic is None


async def test_validation_back_preview_edit_cancel(db, telegram):
    bot, dispatcher = telegram
    await dispatcher.feed_update(bot, callback_update(data='emp:add'))
    await answer(bot, dispatcher, 'x' * 101)
    assert 'Шаг 1' in last_view(bot).text and 'Проверьте' in last_view(bot).text
    await answer(bot, dispatcher, 'Примеров')
    await click(bot, dispatcher, 'Назад')
    await answer(bot, dispatcher, 'Образцов')
    await answer(bot, dispatcher, 'Тест')
    await click(bot, dispatcher, 'Пропустить')
    await answer(bot, dispatcher, '31.02')
    assert 'Шаг 4' in last_view(bot).text
    await answer(bot, dispatcher, '29.02')
    for _ in range(4):
        await click(bot, dispatcher, 'Пропустить')
    await click(bot, dispatcher, 'Изменить — Имя')
    await answer(bot, dispatcher, 'Пример')
    assert 'Пример' in last_view(bot).text
    await click(bot, dispatcher, 'Отмена')
    assert (await db.employees('search', 10001, private=True))[1] == 0


async def test_stale_button_and_cross_user_nonce(db, telegram):
    await register(db, 10002, Role.MANAGER)
    bot, dispatcher = telegram
    await dispatcher.feed_update(bot, callback_update(data='emp:add'))
    old = find(bot, 'Назад')
    await answer(bot, dispatcher, 'Примеров')
    await dispatcher.feed_update(bot, callback_update(data=old))
    assert 'устарела' in sent_methods(bot)[-1].text
    await dispatcher.feed_update(bot, callback_update(data='emp:add', actor=10002))
    await dispatcher.feed_update(bot, callback_update(data=old, actor=10002))
    assert 'устарела' in sent_methods(bot)[-1].text


async def test_role_revocation_during_dialog(db, telegram):
    await register(db, 10002, Role.MANAGER)
    bot, dispatcher = telegram
    await dispatcher.feed_update(bot, callback_update(data='emp:add', actor=10002))
    await db.call('change_user', 10001, 10002, role=Role.EMPLOYEE, private=True)
    await answer(bot, dispatcher, 'Примеров', actor=10002)
    assert 'Доступ запрещён' in sent_methods(bot)[-1].text
    assert (await db.employees('search', 10001, private=True))[1] == 0


async def test_expiry_restart_and_command_interruption(db, telegram):
    bot, dispatcher = telegram
    await preview_employee(bot, dispatcher)
    data = find(bot, 'Сохранить')
    state = dispatcher.fsm.get_context(bot=bot, chat_id=10001, user_id=10001)
    await state.update_data(expires=time.time() - 1)
    await dispatcher.feed_update(bot, callback_update(data=data))
    assert 'истёк' in last_view(bot).text
    await dispatcher.feed_update(bot, callback_update(data='emp:add'))
    await answer(bot, dispatcher, '/menu')
    assert await state.get_state() is None
    await dispatcher.feed_update(bot, callback_update(data=data))
    assert (await db.employees('search', 10001, private=True))[1] == 0


async def test_navigation_requires_abandon_confirmation(db, telegram):
    bot, dispatcher = telegram
    await dispatcher.feed_update(bot, callback_update(data='emp:add'))
    await answer(bot, dispatcher, 'Примеров')
    await dispatcher.feed_update(bot, callback_update(data='menu:home'))
    assert 'незавершённый' in last_view(bot).text
    await click(bot, dispatcher, 'Продолжить')
    assert 'Шаг 2' in last_view(bot).text
    await answer(bot, dispatcher, '/cancel')
    assert (await db.employees('search', 10001, private=True))[1] == 0


async def test_edit_employee_and_conflict(db, telegram):
    from tests.test_employees import create
    person = await create(db)
    bot, dispatcher = telegram
    await dispatcher.feed_update(bot, callback_update(data=f'emp:edit:{person.id}'))
    await click(bot, dispatcher, 'Изменить — Имя')
    await answer(bot, dispatcher, 'Обновлён')
    await click(bot, dispatcher, 'Сохранить')
    assert (await db.employees('get', 10001, person.id, private=True)).first_name == 'Обновлён'
    await dispatcher.feed_update(bot, callback_update(data=f'emp:edit:{person.id}'))
    await click(bot, dispatcher, 'Изменить — Имя')
    await answer(bot, dispatcher, 'Старый черновик')
    await db.employees('update', 10001, person.id, {'first_name': 'Конкурентное изменение'}, private=True)
    await click(bot, dispatcher, 'Сохранить')
    assert 'изменилась' in last_view(bot).text
    assert (await db.employees('get', 10001, person.id, private=True)).first_name == 'Конкурентное изменение'


async def test_unexpected_attachment_keeps_current_step(db, telegram):
    bot, dispatcher = telegram
    await dispatcher.feed_update(bot, callback_update(data='emp:add'))
    await dispatcher.feed_update(bot, message_update(text=None))
    assert 'Шаг 1' in last_view(bot).text
