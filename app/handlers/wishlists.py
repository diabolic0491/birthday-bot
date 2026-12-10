from aiogram import F, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from app.handlers.common import execute
from app.keyboards import main_menu
from app.services.access import AccessDenied, InvalidAction
from app.services.wishlists import STAFF, WishlistService


HELP = (
    'Вишлист необязателен и может быть пустым.\n'
    '/wishlist — мой список\n/wishlists [страница] [имя или фамилия] — коллеги\n'
    '/wishlist ID_сотрудника [страница]\n/wish ID_позиции — подробнее\n'
    '/wish_add предмет=Тестовая книга; ссылка=https://example.invalid/book; стоимость=25.50\n'
    '/wish_edit ID_позиции предмет=Другое пожелание; ссылка=; стоимость=\n'
    '/wish_delete ID_позиции\n'
    'Необязательные поля: ссылка HTTP(S), стоимость, валюта (BYN по умолчанию). '
    'Пустое значение очищает ссылку или стоимость. Поля разделяются точкой с запятой.\n'
    'Admin/manager могут добавить позицию коллеге: /wish_add_for ID_сотрудника предмет=Тестовая книга\n'
    'В списке только пожелания. Решения о покупке и заметки организаторов сюда не добавляются.'
)


def fields(text):
    names = {'предмет': 'title', 'ссылка': 'url', 'стоимость': 'estimated_cost', 'валюта': 'currency'}
    values = {}
    for part in text.split(';'):
        key, separator, value = part.strip().partition('=')
        key, value = key.strip().lower(), value.strip()
        if not separator or key not in names or names[key] in values:
            raise InvalidAction
        values[names[key]] = value or None
    return values


def button(label, data):
    return InlineKeyboardButton(text=label, callback_data=data)


def price(item):
    return (f'{item["estimated_cost"]:.2f} {item["currency"]}'
            if item['estimated_cost'] is not None else 'не указана')


def build_wishlist_router(sessions):
    router = Router(name='wishlists')

    async def directory(access, actor_id, private, page=0, query=''):
        rows = await WishlistService(access.repo.session).directory(actor_id, private=private, page=page, query=query)
        text = f'Вишлисты коллег, страница {page+1}.\n' + '\n'.join(f'№{row["id"]}: {row["name"]}' for row in rows)
        if not rows:
            text += 'Сотрудники не найдены.'
        buttons = [[button(row['name'][:60], f'wish:list:{row["id"]}:0')] for row in rows]
        nav = []
        for target, label in ((page-1, 'Назад'), (page+1, 'Далее')):
            if target < 0 or (target > page and len(rows) < 8):
                continue
            if query:
                text += f'\n{label}: /wishlists {target+1} {query}'
            else:
                nav.append(button(label, f'wish:directory:{target}'))
        if nav:
            buttons.append(nav)
        buttons.append([button('Мой вишлист', 'wish:own')])
        return text, InlineKeyboardMarkup(inline_keyboard=buttons)

    async def listing(access, actor_id, private, employee_id=None, page=0):
        actor = await access.require(actor_id, private=private)
        if employee_id is None and actor.employee_id is None:
            return ('Карточка сотрудника не привязана. Обратитесь к администратору. '
                    'Выберите вишлист коллеги.'), InlineKeyboardMarkup(inline_keyboard=[[button('Коллеги', 'wish:directory:0'), button('Главное меню', 'menu:home')]])
        result = await WishlistService(access.repo.session).list(actor_id, employee_id, private=private, page=page)
        text = f'Вишлист: {result["name"]}. Страница {page+1}.\n'
        text += '\n'.join(f'№{item["id"]}: {item["title"]} — {price(item)}' for item in result['items'])
        if not result['items']:
            text += 'Пожеланий пока нет. Вишлист необязателен.'
        buttons = [[button(item['title'][:60], f'wish:card:{item["id"]}')] for item in result['items']]
        nav = []
        if page:
            nav.append(button('Назад', f'wish:list:{result["employee_id"]}:{page-1}'))
        if len(result['items']) == 8:
            nav.append(button('Далее', f'wish:list:{result["employee_id"]}:{page+1}'))
        if nav:
            buttons.append(nav)
        if result['can_edit']:
            buttons.append([button('Добавить пожелание', f'ux:wish_add:{result["employee_id"]}:0')])
        buttons.append([button('Коллеги', 'wish:directory:0'), button('Главное меню', 'menu:home')])
        return text, InlineKeyboardMarkup(inline_keyboard=buttons)

    async def card(access, actor_id, private, item_id):
        item = await WishlistService(access.repo.session).get(actor_id, item_id, private=private)
        text = (f'Пожелание №{item["id"]}: {item["title"]}\nСотрудник: {item["name"]}\n'
                f'Ориентировочная стоимость: {price(item)}\nСсылка: {item["url"] or "не указана"}')
        buttons = []
        if item['url']:
            buttons.append([InlineKeyboardButton(text='Открыть ссылку', url=item['url'])])
        if item['can_edit']:
            buttons.append([button('Редактировать', f'wish:edit:{item_id}'), button('Удалить позицию', f'wish:delete:{item_id}')])
        buttons.append([button('К вишлисту', f'wish:list:{item["employee_id"]}:0')])
        return text, InlineKeyboardMarkup(inline_keyboard=buttons)

    @router.message(Command('wishlist', 'wishlists', 'wish', 'wish_add', 'wish_add_for', 'wish_edit', 'wish_delete'))
    async def command(message: Message, command: CommandObject):
        async def action(access, actor_id, private):
            service = WishlistService(access.repo.session)
            name, args = command.command, (command.args or '').split()
            actor = await access.require(actor_id, private=private)
            if name == 'wishlists':
                page = int(args.pop(0))-1 if args and args[0].isdigit() else 0
                return await directory(access, actor_id, private, page, ' '.join(args))
            if name == 'wishlist':
                if len(args) > 2:
                    raise InvalidAction
                return await listing(access, actor_id, private, int(args[0]) if args else None,
                                     int(args[1])-1 if len(args) == 2 else 0)
            if name == 'wish_add':
                if actor.employee_id is None:
                    return 'Карточка сотрудника не привязана. Обратитесь к администратору.', main_menu(actor.role)
                if not command.args:
                    return HELP, main_menu(actor.role)
                item_id = await service.create(actor_id, fields(command.args), private=private)
                return f'Пожелание №{item_id} добавлено. /wish {item_id}', None
            if name == 'wish_add_for':
                await access.require(actor_id, private=private, roles=STAFF)
            if name in {'wish_add_for', 'wish_edit'}:
                identifier, separator, text = (command.args or '').partition(' ')
                if not separator:
                    raise InvalidAction
                if name == 'wish_add_for':
                    item_id = await service.create(actor_id, fields(text), private=private, employee_id=int(identifier))
                    return f'Пожелание №{item_id} добавлено. /wish {item_id}', None
                await service.update(actor_id, int(identifier), fields(text), private=private)
                return 'Пожелание обновлено.', None
            if len(args) != 1:
                raise InvalidAction
            if name == 'wish':
                return await card(access, actor_id, private, int(args[0]))
            await service.delete(actor_id, int(args[0]), private=private)
            return 'Пожелание удалено.', None
        await execute(sessions, message, action, disable_preview=True)

    @router.callback_query(F.data.startswith('wish:'))
    async def callback(query: CallbackQuery):
        async def action(access, actor_id, private):
            args = query.data.split(':')
            if args == ['wish', 'help']:
                return HELP, main_menu((await access.require(actor_id, private=private)).role)
            if args == ['wish', 'own']:
                return await listing(access, actor_id, private)
            if len(args) == 4 and args[1] == 'list':
                return await listing(access, actor_id, private, int(args[2]), int(args[3]))
            if len(args) != 3:
                raise InvalidAction
            if args[1] == 'directory':
                return await directory(access, actor_id, private, int(args[2]))
            if args[1] == 'card':
                return await card(access, actor_id, private, int(args[2]))
            service = WishlistService(access.repo.session)
            if args[1] == 'edit':
                item = await service.get(actor_id, int(args[2]), private=private)
                if not item['can_edit']:
                    raise AccessDenied
                return f'/wish_edit {item["id"]} предмет=Новое пожелание\n{HELP}', main_menu(
                    (await access.require(actor_id, private=private)).role)
            if args[1] == 'delete':
                await service.delete(actor_id, int(args[2]), private=private)
                return 'Пожелание удалено.', None
            raise InvalidAction
        await execute(sessions, query, action, disable_preview=True)

    return router
