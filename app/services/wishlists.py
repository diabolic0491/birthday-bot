from app.audit import snapshot
import re

from sqlalchemy import select

from pydantic import HttpUrl, TypeAdapter, ValidationError

from app.models import Role, WishlistItem
from app.money import money
from app.repositories.access import AccessRepository
from app.repositories.collections import audit
from app.repositories.wishlists import WishlistRepository
from app.services.access import AccessDenied, AccessService, InvalidAction


STAFF = {Role.ADMIN, Role.MANAGER}
URL_ADAPTER = TypeAdapter(HttpUrl)


def wishlist_values(data, existing=None):
    allowed = {'title', 'url', 'estimated_cost', 'currency'}
    if not isinstance(data, dict) or not data or data.keys() - allowed:
        raise InvalidAction
    values = {key: getattr(existing, key) for key in allowed} if existing else {'currency': 'BYN'}
    values.update(data)
    title = values.get('title')
    if (not isinstance(title, str) or not 1 <= len(title.strip()) <= 200
            or any((ord(char) < 32 and char != '\n') or ord(char) == 127 for char in title)):
        raise InvalidAction
    values['title'] = title.strip()
    url = values.get('url')
    if url is not None:
        if not isinstance(url, str) or len(url) > 2048 or any(ord(char) < 32 or ord(char) == 127 for char in url):
            raise InvalidAction
        url = url.strip()
        if url:
            if any(char.isspace() for char in url) or '\\' in url:
                raise InvalidAction
            try:
                parsed = URL_ADAPTER.validate_python(url)
            except ValidationError:
                raise InvalidAction from None
            if parsed.username is not None or parsed.password is not None:
                raise InvalidAction
            url = str(parsed)
            if len(url) > 2048:
                raise InvalidAction
        values['url'] = url or None
    else:
        values['url'] = None
    values['estimated_cost'] = money(values.get('estimated_cost'), optional=True)
    if not isinstance(values.get('currency'), str) or not re.fullmatch('[A-Z]{3}', values['currency']):
        raise InvalidAction
    return values


class WishlistService:
    def __init__(self, session):
        self.session = session
        self.repo = WishlistRepository(session)
        self.access_repo = AccessRepository(session)
        self.access = AccessService(self.access_repo)

    async def _authorize(self, actor_id, private, write=False):
        if write:
            await self.access_repo.lock_changes()
        return await self.access.require(actor_id, private=private)

    def _page(self, page):
        if type(page) is not int or not 0 <= page <= 10000:
            raise InvalidAction

    async def _target(self, actor, employee_id, *, write=False):
        if type(employee_id) is not int or not 0 < employee_id < 2**31:
            raise InvalidAction
        employee = await self.access_repo.employee(employee_id)
        if employee is None or not employee.is_active:
            raise AccessDenied
        if actor.employee_id != employee_id and actor.role not in STAFF:
            raise AccessDenied
        return employee

    def _projection(self, item):
        return {key: getattr(item, key) for key in ('id', 'employee_id', 'title', 'url', 'estimated_cost', 'currency')}

    async def directory(self, actor_id, *, private, query='', page=0):
        actor = await self._authorize(actor_id, private)
        if actor.role not in STAFF:
            raise AccessDenied
        self._page(page)
        if not isinstance(query, str) or len(query) > 100:
            raise InvalidAction
        return [{'id': row.id, 'name': f'{row.last_name} {row.first_name}'}
                for row in await self.repo.directory(query.strip(), page)]

    async def list(self, actor_id, employee_id=None, *, private, page=0):
        actor = await self._authorize(actor_id, private)
        self._page(page)
        employee_id = actor.employee_id if employee_id is None else employee_id
        employee = await self._target(actor, employee_id)
        return {'employee_id': employee.id, 'name': f'{employee.last_name} {employee.first_name}',
                'can_edit': actor.employee_id == employee.id or actor.role in STAFF,
                'items': [self._projection(item) for item in await self.repo.items(employee.id, page)]}

    async def _item(self, actor, item_id, *, write=False):
        if type(item_id) is not int or not 0 < item_id < 2**31:
            raise InvalidAction
        item = await self.repo.get(item_id)
        if item is None:
            raise InvalidAction
        employee = await self._target(actor, item.employee_id, write=write)
        return item, employee

    async def get(self, actor_id, item_id, *, private):
        actor = await self._authorize(actor_id, private)
        item, employee = await self._item(actor, item_id)
        return self._projection(item) | {'name': f'{employee.last_name} {employee.first_name}',
                                        'can_edit': actor.employee_id == employee.id or actor.role in STAFF}

    async def create(self, actor_id, data, *, private, employee_id=None, request_key=None):
        actor = await self._authorize(actor_id, private, True)
        employee_id = actor.employee_id if employee_id is None else employee_id
        employee = await self._target(actor, employee_id, write=True)
        values = wishlist_values(data)
        if request_key is not None:
            if not isinstance(request_key, str) or not re.fullmatch(r'[0-9]+:[0-9]+:[0-9]+', request_key) or len(request_key) > 100:
                raise InvalidAction
            previous = await self.session.scalar(select(WishlistItem).where(WishlistItem.request_key == request_key))
            if previous is not None:
                if previous.employee_id != employee.id:
                    raise AccessDenied
                return previous.id
        item = WishlistItem(employee_id=employee.id, request_key=request_key, **values)
        self.session.add(item)
        employee.version += 1
        await self.session.flush()
        audit(self.session, actor.id, 'wishlist', item.id, 'created', {'fields': sorted(data)})
        return item.id

    async def update(self, actor_id, item_id, data, *, private):
        actor = await self._authorize(actor_id, private, True)
        item, employee = await self._item(actor, item_id, write=True)
        before=snapshot(item)
        for key, value in wishlist_values(data, item).items():
            setattr(item, key, value)
        item.updated_at = await self.access_repo.now()
        employee.version += 1
        audit(self.session, actor.id, 'wishlist', item.id, 'updated', {'fields': sorted(data)},before=before)
        await self.session.flush()

    async def delete(self, actor_id, item_id, *, private):
        actor = await self._authorize(actor_id, private, True)
        item, employee = await self._item(actor, item_id, write=True)
        employee.version += 1
        before=snapshot(item)
        await self.session.delete(item)
        audit(self.session, actor.id, 'wishlist', item.id, 'deleted',before=before)
        await self.session.flush()
