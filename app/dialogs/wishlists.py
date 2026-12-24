from aiogram.types import InlineKeyboardMarkup

from app.dialogs.core import DialogConflict, Field, button
from app.services.wishlists import WishlistService, wishlist_values


class WishlistForm:
    title = 'Пожелание'
    fields = (
        Field('title', 'Предмет', 'Что бы вы хотели получить? Например, книга.'),
        Field('url', 'Ссылка', 'Введите HTTP(S)-ссылку или пропустите.', optional=True),
        Field('estimated_cost', 'Стоимость', 'Введите ориентировочную стоимость. Например, 25.50. Можно 0.', optional=True),
        Field('currency', 'Валюта', 'Выберите валюту или введите три заглавные латинские буквы.', choices=True, custom=True),
    )

    async def authorize(self, session, actor_id, private, draft=None):
        service = WishlistService(session)
        actor = await service._authorize(actor_id, private)
        if draft:
            await service._target(actor, draft['values']['employee_id'], write=True)

    async def initial(self, session, actor_id, private, target):
        service = WishlistService(session)
        actor = await service._authorize(actor_id, private)
        target = target if target is not None else actor.employee_id
        await service._target(actor, target, write=True)
        return {'currency': 'BYN', 'employee_id': target}, None

    async def options(self, session, actor_id, draft, field):
        return [('BYN', 'BYN'), ('RUB', 'RUB'), ('USD', 'USD'), ('EUR', 'EUR')]

    async def validate(self, session, draft, field, value):
        values = dict(draft['values'])
        values[field.key] = value
        wishlist_values({'title': 'Предмет', **{k: v for k, v in values.items() if k != 'employee_id'}})
        return values

    async def preview(self, session, draft):
        values = wishlist_values(self.values(draft))
        return ('Проверьте пожелание.\n' + values['title'] +
                f'\nСсылка — {values["url"] or "не указана"}\nСтоимость — '
                f'{values["estimated_cost"] if values["estimated_cost"] is not None else "не указана"} {values["currency"]}')

    def values(self, draft):
        return {k: v for k, v in draft['values'].items() if k != 'employee_id'}

    async def save(self, session, actor_id, draft):
        owner = draft['target'] or draft['values']['employee_id']
        identifier = await WishlistService(session).create(actor_id, self.values(draft), private=True, employee_id=owner)
        return 'Пожелание добавлено.', InlineKeyboardMarkup(inline_keyboard=[
            [button('Открыть пожелание', f'wish:card:{identifier}')],
            [button('К вишлисту', f'wish:list:{owner}:0')]])


class WishlistEditForm(WishlistForm):
    review_first = True
    title = 'Редактирование пожелания'

    async def authorize(self, session, actor_id, private, draft=None):
        service = WishlistService(session)
        actor = await service._authorize(actor_id, private)
        if draft:
            await service._item(actor, draft['target'], write=True)

    async def initial(self, session, actor_id, private, target):
        service = WishlistService(session)
        actor = await service._authorize(actor_id, private)
        item, _ = await service._item(actor, target, write=True)
        values = service._projection(item)
        values.pop('id')
        if values['estimated_cost'] is not None:
            values['estimated_cost'] = str(values['estimated_cost'])
        return values, item.updated_at.isoformat()

    async def save(self, session, actor_id, draft):
        service = WishlistService(session)
        await service.access_repo.lock_changes()
        actor = await service._authorize(actor_id, True)
        item, _ = await service._item(actor, draft['target'], write=True)
        if item.updated_at.isoformat() != draft['snapshot']:
            raise DialogConflict(('Пожелание изменилось. Откройте актуальную карточку.',
                                  InlineKeyboardMarkup(inline_keyboard=[[button('Открыть', f'wish:card:{item.id}')]])))
        await service.update(actor_id, item.id, self.values(draft), private=True)
        return 'Пожелание обновлено.', InlineKeyboardMarkup(inline_keyboard=[[button('Открыть', f'wish:card:{item.id}')]])


class SimpleWishForm(WishlistForm):
    immediate = True
    fields = (Field('title', 'Пожелание', 'Что ты хочешь получить на день рождения? Напиши обычным сообщением (до 200 символов)'),)

    async def save(self, session, actor_id, draft):
        owner = draft['values']['employee_id']
        identifier = await WishlistService(session).create(
            actor_id, self.values(draft), private=True, employee_id=owner, request_key=draft['request_key'])
        return 'Добавлено.', InlineKeyboardMarkup(inline_keyboard=[
            [button('Изменить / добавить ссылку или цену', f'wish:edit:{identifier}')],
            [button('Ещё пожелание', f'ux:wish_add:{owner}:0'), button('Готово', f'wish:list:{owner}:0')]])
