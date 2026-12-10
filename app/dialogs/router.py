from aiogram import F, Router
from aiogram.types import CallbackQuery, Message

from app.dialogs.core import ActiveDialog, DialogCallback, DialogController, DialogNavigation
from app.dialogs.employees import EmployeeEditForm, EmployeeForm


def build_dialog_router(sessions):
    controller = DialogController(sessions, {'employee_add': EmployeeForm(), 'employee_edit': EmployeeEditForm()})
    router = Router(name='dialogs')

    @router.callback_query(F.data == 'emp:add')
    async def add_employee(query: CallbackQuery, state):
        await controller.begin(query, state, 'employee_add')

    @router.callback_query(F.data.regexp(r'^emp:edit:[1-9][0-9]{0,8}$'))
    async def edit_employee(query: CallbackQuery, state):
        await controller.begin(query, state, 'employee_edit', int(query.data.split(':')[2]))

    @router.callback_query(DialogCallback.filter())
    async def step(query: CallbackQuery, callback_data: DialogCallback, state):
        await controller.handle(query, state, callback_data)

    @router.message(ActiveDialog())
    async def answer(message: Message, state):
        await controller.handle(message, state)

    return router, DialogNavigation(controller)
