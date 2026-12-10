from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.models import AuditLog, Employee, Role, WishlistItem
from app.services.access import AccessDenied, InvalidAction
from tests.test_access import register
from tests.test_employees import create as employee


async def setup(db):
    await register(db, 10002)
    owner = await employee(db, first_name='Владелец', telegram_id=10002, comment='synthetic_private_comment')
    await register(db, 10003)
    colleague = await employee(db, first_name='Коллега', telegram_id=10003)
    return owner, colleague


async def test_empty_wishlist_and_optional_fields(db):
    owner, _ = await setup(db)
    result = await db.wishlists('list', 10002, private=True)
    assert result['items'] == [] and result['can_edit']
    item_id = await db.wishlists('create', 10002, {'title': 'Тестовая книга'}, private=True)
    item = await db.wishlists('get', 10001, item_id, private=True)
    assert item['title'] == 'Тестовая книга' and item['url'] is None and item['estimated_cost'] is None
    assert item['currency'] == 'BYN' and item['can_edit']
    assert (await db.wishlists('list', 10001, owner.id, private=True))['items'][0]['id'] == item_id


async def test_owner_crud_price_zero_and_clearing(db):
    owner, _ = await setup(db)
    item_id = await db.wishlists('create', 10002, {'title': 'Тестовая книга',
        'url': 'https://example.invalid/book?variant=test', 'estimated_cost': '25.50'}, private=True)
    await db.wishlists('update', 10002, item_id, {'title': 'Другая книга', 'estimated_cost': '0'}, private=True)
    item = await db.wishlists('get', 10002, item_id, private=True)
    assert item['estimated_cost'] == Decimal('0.00') and item['title'] == 'Другая книга'
    await db.wishlists('update', 10002, item_id, {'url': None, 'estimated_cost': None, 'currency': 'EUR'}, private=True)
    item = await db.wishlists('get', 10002, item_id, private=True)
    assert item['url'] is None and item['estimated_cost'] is None and item['currency'] == 'EUR'
    await db.wishlists('delete', 10002, item_id, private=True)
    assert (await db.wishlists('list', 10002, private=True))['items'] == []


async def test_colleague_cannot_read_or_write_other_items(db):
    owner, _ = await setup(db)
    item_id = await db.wishlists('create', 10002, {'title': 'Тест'}, private=True)
    for method, args, kwargs in [
        ('create', ({'title': 'Подмена'},), {'employee_id': owner.id}),
        ('update', (item_id, {'title': 'Подмена'}), {}), ('delete', (item_id,), {}),
    ]:
        with pytest.raises(AccessDenied):
            await db.wishlists(method, 10003, *args, private=True, **kwargs)
    with pytest.raises(AccessDenied):
        await db.wishlists('get', 10003, item_id, private=True)


@pytest.mark.parametrize('role', [Role.ADMIN, Role.MANAGER])
async def test_staff_can_manage_other_wishlists(db, role):
    owner, _ = await setup(db)
    await register(db, 10004, role)
    identifier = await db.wishlists('create', 10004, {'title': 'Тест'}, private=True, employee_id=owner.id)
    await db.wishlists('update', 10004, identifier, {'estimated_cost': '12.30'}, private=True)
    assert (await db.wishlists('get', 10002, identifier, private=True))['estimated_cost'] == Decimal('12.30')
    await db.wishlists('delete', 10004, identifier, private=True)


@pytest.mark.parametrize('data', [
    {}, {'title': None}, {'title': ' '}, {'title': 'x' * 201}, {'title': 'Тест\x00'},
    {'title': 'Тест', 'url': 'javascript:alert(1)'}, {'title': 'Тест', 'url': 'ftp://example.invalid/book'},
    {'title': 'Тест', 'url': 'https://'}, {'title': 'Тест', 'url': 'https://example.invalid:bad/book'},
    {'title': 'Тест', 'url': 'https://user:password@example.invalid/book'},
    {'title': 'Тест', 'url': 'https://example.invalid/has space'},
    {'title': 'Тест', 'url': 'https://example.invalid\x00/book'},
    {'title': 'Тест', 'url': 'https://example.invalid/\nbook'},
    {'title': 'Тест', 'url': 'https://example.invalid/' + 'x' * 2048},
    {'title': 'Тест', 'estimated_cost': '-1'}, {'title': 'Тест', 'estimated_cost': 'NaN'},
    {'title': 'Тест', 'estimated_cost': 'Infinity'}, {'title': 'Тест', 'estimated_cost': '1.001'},
    {'title': 'Тест', 'estimated_cost': 1.2}, {'title': 'Тест', 'currency': 'byn'},
    {'title': 'Тест', 'employee_id': 99999}, {'title': 'Тест', 'collection_id': 1},
    {'title': 'Тест', 'purchased': True}, {'title': 'Тест', 'organizer_note': 'hidden'},
])
async def test_validation_is_in_service_and_rejects_purchase_metadata(db, data):
    owner, _ = await setup(db)
    with pytest.raises(InvalidAction):
        await db.wishlists('create', 10002, data, private=True)
    assert (await db.wishlists('list', 10002, private=True))['items'] == []


async def test_all_actions_require_private_authorized_user(db):
    owner, _ = await setup(db)
    identifier = await db.wishlists('create', 10002, {'title': 'Тест'}, private=True)
    for method, args in [('directory', ()), ('list', (owner.id,)), ('get', (identifier,)),
                         ('create', ({'title': 'Тест'},)), ('update', (identifier, {'title': 'Другое'})),
                         ('delete', (identifier,))]:
        with pytest.raises(AccessDenied):
            await db.wishlists(method, 10002, *args, private=False)
        with pytest.raises(AccessDenied):
            await db.wishlists(method, 99999, *args, private=True)


async def test_archived_target_and_blocked_actor_are_checked(db):
    owner, _ = await setup(db)
    identifier = await db.wishlists('create', 10002, {'title': 'Тест'}, private=True)
    await db.employees('set_active', 10001, owner.id, False, private=True)
    assert owner.id not in {row['id'] for row in await db.wishlists('directory', 10001, private=True)}
    for method, args, kwargs in [('list', (owner.id,), {}), ('get', (identifier,), {}),
                                  ('update', (identifier, {'title': 'Новое'}), {}),
                                  ('create', ({'title': 'Тест'},), {'employee_id': owner.id})]:
        with pytest.raises(AccessDenied):
            await db.wishlists(method, 10001, *args, private=True, **kwargs)
    await db.employees('set_active', 10001, owner.id, True, private=True)
    assert (await db.wishlists('get', 10002, identifier, private=True))['title'] == 'Тест'
    await db.call('change_user', 10001, 10002, private=True, active=False)
    with pytest.raises(AccessDenied):
        await db.wishlists('get', 10002, identifier, private=True)


async def test_current_role_and_owner_binding_are_used(db):
    owner, colleague = await setup(db)
    await register(db, 10004, Role.MANAGER)
    identifier = await db.wishlists('create', 10002, {'title': 'Тест'}, private=True)
    await db.call('change_user', 10001, 10004, private=True, role=Role.EMPLOYEE)
    with pytest.raises(AccessDenied):
        await db.wishlists('update', 10004, identifier, {'title': 'Подмена'}, private=True)
    await db.employees('update', 10001, owner.id, {'telegram_id': None}, private=True)
    await db.employees('update', 10001, colleague.id, {'telegram_id': None}, private=True)
    await db.employees('update', 10001, colleague.id, {'telegram_id': 10002}, private=True)
    await db.call('change_user', 10001, 10002, private=True, active=True)
    with pytest.raises(AccessDenied):
        await db.wishlists('delete', 10002, identifier, private=True)


async def test_directory_has_only_public_names_and_escaped_search(db):
    owner, _ = await setup(db)
    directory = await db.wishlists('directory', 10001, private=True, query='владелец')
    assert directory == [{'id': owner.id, 'name': 'Примеров Владелец'}]
    assert all(set(row) == {'id', 'name'} for row in directory)
    assert await db.wishlists('directory', 10001, private=True, query='%_') == []


async def test_pagination_and_audit_without_url_or_purchase_state(db):
    owner, _ = await setup(db)
    for index in range(10):
        await db.wishlists('create', 10002, {'title': f'Тест {index:02}',
            'url': f'https://example.invalid/book/{index}'}, private=True)
    first = await db.wishlists('list', 10001, owner.id, private=True)
    second = await db.wishlists('list', 10001, owner.id, private=True, page=1)
    assert len(first['items']) == 8 and len(second['items']) == 2
    assert not {row['id'] for row in first['items']} & {row['id'] for row in second['items']}
    async with db.sessions() as session:
        audits = list(await session.scalars(select(AuditLog).where(AuditLog.entity == 'wishlist')))
        assert len(audits) == 10 and all(row.actor_id and row.created_at and row.collection_id is None for row in audits)
        assert all('example.invalid' not in str(row.details) for row in audits)


async def test_wishlist_changes_invalidate_employee_delete_confirmation(db):
    owner, _ = await setup(db)
    _, token = await db.employees('request_delete', 10001, owner.id, private=True)
    await db.wishlists('create', 10002, {'title': 'Тест'}, private=True)
    with pytest.raises(InvalidAction):
        await db.employees('confirm_delete', 10001, token, private=True)
    _, token = await db.employees('request_delete', 10001, owner.id, private=True)
    await db.employees('confirm_delete', 10001, token, private=True)
    async with db.sessions() as session:
        assert await session.scalar(select(func.count()).select_from(WishlistItem)) == 0


async def test_wishlist_does_not_reveal_birthday_collection(db):
    from tests.test_collections import setup as collection_setup
    identifier, _, birthday, _ = await collection_setup(db)
    item_id = await db.wishlists('create', 10001, {'title': 'Публичное пожелание', 'estimated_cost': '12'},
                                  private=True, employee_id=birthday.id)
    item = await db.wishlists('get', 10002, item_id, private=True)
    assert item['title'] == 'Публичное пожелание' and item['can_edit']
    assert not {'collection_id', 'purchased', 'responsible_id', 'gift_cost', 'organizer_note'} & item.keys()
    with pytest.raises(AccessDenied):
        await db.collections('report', 10002, identifier, private=True)
