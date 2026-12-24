from aiogram.types import BufferedInputFile, CallbackQuery, LinkPreviewOptions, Message

from app.excel import ExcelError
from app.repositories.access import AccessRepository
from app.services.access import AccessDenied, SectionUnavailable, AccessService, InvalidAction, InvalidInvitation


DENIED = 'Доступ запрещён. Используйте личный чат и действующее приглашение.'


async def execute(sessions, event, action, roles=None, *, disable_preview=False):
    message = event.message if isinstance(event, CallbackQuery) else event
    actor_id = event.from_user.id if event.from_user else 0
    private = (isinstance(message, Message) and message.chat.type == 'private'
               and message.chat.id == actor_id)
    try:
        async with sessions.begin() as session:
            session.info["audit_source"]="bot"
            service = AccessService(AccessRepository(session))
            if roles is not False:
                await service.require(actor_id, private=private, roles=roles)
            elif not private:
                raise AccessDenied
            result = await action(service, actor_id, private)
    except SectionUnavailable:
        result = ('Этот раздел больше недоступен', None)
    except AccessDenied:
        result = (DENIED, None)
    except InvalidInvitation:
        result = ('Приглашение недействительно, истекло или уже использовано.', None)
    except ExcelError:
        result = ('Excel: проверьте шаблон, значения и размер файла. '
                  'Лимиты: 2 МБ, один лист, 1000 сотрудников. '
                  'При конфликте подтверждения загрузите файл заново. /excel_template', None)
    except (InvalidAction, ValueError, IndexError):
        result = ('Действие недоступно. Проверьте данные.', None)
    if result is None:
        return
    # Responses follow commit, so Telegram failures cannot roll back a mutation.
    options = {'link_preview_options': LinkPreviewOptions(is_disabled=True)} if disable_preview else {}
    if isinstance(result[0], BufferedInputFile):
        await message.answer_document(result[0])
    elif isinstance(event, CallbackQuery):
        if result[1] is None:
            await event.answer(result[0], show_alert=True)
        else:
            from app.dialogs.core import respond
            await respond(event, *result)
    else:
        await event.answer(result[0], reply_markup=result[1], **options)
