from aiogram.types import CallbackQuery, LinkPreviewOptions, Message

from app.repositories.access import AccessRepository
from app.services.access import AccessDenied, AccessService, InvalidAction, InvalidInvitation


DENIED = 'Доступ запрещён. Используйте личный чат и действующее приглашение.'


async def execute(sessions, event, action, roles=None, *, disable_preview=False):
    message = event.message if isinstance(event, CallbackQuery) else event
    actor_id = event.from_user.id if event.from_user else 0
    private = (isinstance(message, Message) and message.chat.type == 'private'
               and message.chat.id == actor_id)
    try:
        async with sessions.begin() as session:
            service = AccessService(AccessRepository(session))
            if roles is not False:
                await service.require(actor_id, private=private, roles=roles)
            elif not private:
                raise AccessDenied
            result = await action(service, actor_id, private)
    except AccessDenied:
        result = (DENIED, None)
    except InvalidInvitation:
        result = ('Приглашение недействительно, истекло или уже использовано.', None)
    except (InvalidAction, ValueError, IndexError):
        result = ('Действие недоступно или неверный формат команды. /menu', None)
    # Responses follow commit, so Telegram failures cannot roll back a mutation.
    options = {'link_preview_options': LinkPreviewOptions(is_disabled=True)} if disable_preview else {}
    if isinstance(event, CallbackQuery):
        if result[1] is None:
            await event.answer(result[0], show_alert=True)
        else:
            await event.answer()
            await message.answer(result[0], reply_markup=result[1], **options)
    else:
        await event.answer(result[0], reply_markup=result[1], **options)
