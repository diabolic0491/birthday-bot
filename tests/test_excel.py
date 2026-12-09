import asyncio
from datetime import date, timedelta
from io import BytesIO

import pytest
from openpyxl import Workbook, load_workbook
from sqlalchemy import func, select

from app.excel import HEADERS, MAX_BYTES, ExcelError, LimitedBuffer, read_employees, workbook_bytes
from app.models import Employee, EmployeeImport, Role
from app.services.access import AccessDenied, InvalidAction
from app.services.excel import ExcelService
from tests.test_access import register
from tests.test_handlers import callback_update, message_update, sent_methods, telegram


def content(rows=None):
    return workbook_bytes(HEADERS, rows or [['Тест', 'Примеров', None, 29, 2]])


async def call(db, method, *args, **kwargs):
    async with db.sessions.begin() as session:
        return await getattr(ExcelService(session), method)(*args, private=True, **kwargs)


def test_literal_formulas_are_safe_exported_cells():
    data = workbook_bytes(['Текст'], [['=HYPERLINK("https://example.invalid")'], ['+1'], ['@SUM(A1)'], ['-1']])
    cells = list(load_workbook(BytesIO(data)).active['A'])
    assert all(c.data_type == 's' for c in cells)
    assert cells[1].value.startswith('=')


@pytest.mark.parametrize('bad', [b'broken', b'', b'x' * (MAX_BYTES + 1)])
def test_invalid_files_rejected(bad):
    with pytest.raises(ExcelError):
        read_employees(bad)


def test_formula_and_sparse_coordinates_rejected():
    book = Workbook()
    sheet = book.active
    sheet.append(HEADERS)
    sheet.append(['=1+1', 'Тест', None, 1, 1])
    output = BytesIO()
    book.save(output)
    with pytest.raises(ExcelError):
        read_employees(output.getvalue())
    sheet['A2'] = 'Тест'
    sheet['A500000'] = 'Поздняя строка'
    output = BytesIO()
    book.save(output)
    with pytest.raises(ExcelError):
        read_employees(output.getvalue())


def test_download_buffer_enforces_actual_bytes():
    stream = LimitedBuffer()
    stream.write(b'a' * MAX_BYTES)
    with pytest.raises(ExcelError):
        stream.write(b'b')


async def test_preview_confirm_persisted_idempotent_and_clears_payload(db):
    count, _, errors, token = await call(db, 'preview', 10001, content())
    assert count == 1 and not errors and token
    async with db.sessions() as session:
        assert await session.scalar(select(func.count()).select_from(Employee)) == 0
    assert await call(db, 'confirm', 10001, token) == 1
    assert await call(db, 'confirm', 10001, token) is None
    async with db.sessions() as session:
        assert await session.scalar(select(func.count()).select_from(Employee)) == 1
        assert (await session.scalar(select(EmployeeImport))).payload == []


async def test_duplicates_existing_archived_and_same_file(db):
    duplicate = content([['Тест', 'Примеров', None, 29, 2], [' тест ', 'ПРИМЕРОВ', None, 29, 2]])
    _, _, errors, token = await call(db, 'preview', 10001, duplicate)
    assert errors and token is None
    _, _, _, token = await call(db, 'preview', 10001, content())
    await call(db, 'confirm', 10001, token)
    async with db.sessions.begin() as session:
        (await session.scalar(select(Employee))).is_active = False
    assert (await call(db, 'preview', 10001, content()))[2]


async def test_confirm_revalidates_duplicate_race(db):
    _, _, _, token = await call(db, 'preview', 10001, content())
    await db.employees('create', 10001, dict(first_name='Тест', last_name='Примеров',
                                          birth_day=29, birth_month=2), private=True)
    with pytest.raises(ExcelError):
        await call(db, 'confirm', 10001, token)


async def test_concurrent_confirmation_only_adds_once(db):
    _, _, _, token = await call(db, 'preview', 10001, content())
    results = await asyncio.gather(call(db, 'confirm', 10001, token), call(db, 'confirm', 10001, token))
    assert results.count(1) == 1 and results.count(None) == 1


async def test_expiry_owner_cancel_and_fresh_role(db):
    await register(db, 10002, Role.MANAGER)
    _, _, _, token = await call(db, 'preview', 10001, content())
    with pytest.raises(InvalidAction):
        await call(db, 'confirm', 10002, token)
    async with db.sessions.begin() as session:
        request = await session.scalar(select(EmployeeImport))
        request.expires_at -= timedelta(days=1)
    with pytest.raises(InvalidAction):
        await call(db, 'confirm', 10001, token)
    _, _, _, token = await call(db, 'preview', 10002, content())
    await db.call('change_user', 10001, 10002, role=Role.EMPLOYEE, private=True)
    with pytest.raises(AccessDenied):
        await call(db, 'confirm', 10002, token)
    _, _, _, token = await call(db, 'preview', 10001, content())
    assert await call(db, 'confirm', 10001, token, cancel=True) == 0
    with pytest.raises(InvalidAction):
        await call(db, 'confirm', 10001, token)


async def test_invalid_row_blocks_entire_import_and_telegram_permissions(db):
    rows = [['Тест', 'Примеров', None, 31, 4], ['Другой', 'Примеров', None, 1, 1]]
    assert (await call(db, 'preview', 10001, content(rows)))[3] is None
    await register(db, 10002, Role.MANAGER)
    rows = [['Тест', 'Примеров', None, 1, 1, None, None, None, None, None, 10001]]
    assert (await call(db, 'preview', 10002, content(rows)))[3] is None


async def test_all_export_types_and_dates(db):
    _, _, _, token = await call(db, 'preview', 10001, content())
    await call(db, 'confirm', 10001, token)
    for kind in ('employees', 'events', 'collections', 'calendar'):
        data = await call(db, 'export', 10001, kind, month=date(2027, 2, 1))
        sheet = load_workbook(BytesIO(data)).active
        assert sheet.max_row >= 1
        if kind == 'employees':
            assert sheet['H2'].value and 'понедельник' not in sheet['H2'].value
            assert sheet['I2'].value


async def test_export_denies_manager_and_birthday_admin(db):
    from tests.test_collections import setup
    identifier, _, _, _ = await setup(db)
    # Resolve the beneficiary from the database, independent of fixture IDs.
    from app.models import Collection, User
    async with db.sessions() as session:
        collection = await session.get(Collection, identifier)
        birthday = await session.scalar(select(User).where(User.employee_id == collection.beneficiary_id))
        birthday_id = birthday.telegram_id
    await db.call('change_user', 10001, birthday_id, role=Role.ADMIN, private=True)
    with pytest.raises(AccessDenied):
        await call(db, 'export', birthday_id, 'report', collection_id=identifier)
    data = await call(db, 'export', birthday_id, 'collections')
    assert load_workbook(BytesIO(data)).active.max_row == 1
    await register(db, 10999, Role.MANAGER)
    with pytest.raises(AccessDenied):
        await call(db, 'export', 10999, 'employees')


@pytest.mark.parametrize('text', ['/excel_template', '/excel_export employees', '/excel_confirm abc'])
async def test_group_commands_denied(telegram, text):
    bot, dispatcher = telegram
    await dispatcher.feed_update(bot, message_update(text=text, private=False))
    assert 'Доступ запрещён' in sent_methods(bot)[-1].text


async def test_template_and_callback_handler(db, telegram):
    bot, dispatcher = telegram
    await dispatcher.feed_update(bot, message_update(text='/excel_template'))
    assert sent_methods(bot)[-1].document.filename.endswith('.xlsx')
    _, _, _, token = await call(db, 'preview', 10001, content())
    await dispatcher.feed_update(bot, callback_update(data='excel:confirm:' + token))
    assert 'Добавлено сотрудников: 1' in sent_methods(bot)[-1].text


async def test_report_individual_values_only_for_responsible(db):
    from tests.test_collections import setup
    identifier, _, _, participant = await setup(db)
    await db.collections('record', 10001, identifier, participant.id, '17.35', 'payment', 'excel-test', private=True)
    data = await call(db, 'export', 10001, 'report', collection_id=identifier)
    assert 'Участник' in str(list(load_workbook(BytesIO(data)).active.values))
    await register(db, 10004, Role.ADMIN)
    data = await call(db, 'export', 10004, 'report', collection_id=identifier)
    sheet = load_workbook(BytesIO(data)).active
    assert sheet.max_row == 2  # header and aggregate, with no participant identities
    assert 'Участник' not in str(list(sheet.values))


async def test_upload_normal_entrypoint_and_no_download_for_group(db, telegram, monkeypatch):
    from aiogram import Bot
    from aiogram.types import Document
    calls = []

    async def download(self, document, destination, **kwargs):
        calls.append(document.file_id)
        destination.write(content())
        return destination
    monkeypatch.setattr(Bot, 'download', download)
    bot, dispatcher = telegram
    update = message_update(text='/excel_import')
    doc = Document(file_id='synthetic_file', file_unique_id='synthetic_unique',
                   file_name='employees.xlsx', file_size=5000)
    message = update.message.model_copy(update={'text': None, 'caption': '/excel_import', 'document': doc})
    await dispatcher.feed_update(bot, update.model_copy(update={'message': message}))
    response = sent_methods(bot)[-1]
    assert 'Предпросмотр' in response.text and response.reply_markup
    async with db.sessions() as session:
        assert await session.scalar(select(func.count()).select_from(Employee)) == 0
    update = message_update(text='/excel_import', private=False)
    message = update.message.model_copy(update={'text': None, 'caption': '/excel_import', 'document': doc})
    await dispatcher.feed_update(bot, update.model_copy(update={'message': message}))
    assert calls == ['synthetic_file']
    assert 'Доступ запрещён' in sent_methods(bot)[-1].text


async def test_invalid_export_and_stale_group_callbacks(telegram):
    bot, dispatcher = telegram
    await dispatcher.feed_update(bot, message_update(text='/excel_export report -1'))
    assert 'Действие недоступно' in sent_methods(bot)[-1].text
    await dispatcher.feed_update(bot, callback_update(data='excel:confirm:' + 'a' * 24, private=False))
    assert 'Доступ запрещён' in sent_methods(bot)[-1].text


def test_zip_expansion_limit_and_extra_sheet():
    from zipfile import ZipFile, ZIP_DEFLATED
    stream = BytesIO()
    with ZipFile(stream, 'w', compression=ZIP_DEFLATED) as archive:
        archive.writestr('large.xml', b'a' * (11 * 1024 * 1024))
    with pytest.raises(ExcelError):
        read_employees(stream.getvalue())
    book = Workbook()
    book.create_sheet()
    stream = BytesIO()
    book.save(stream)
    with pytest.raises(ExcelError):
        read_employees(stream.getvalue())


async def test_import_telegram_link_and_transactional_rollback(db, monkeypatch):
    from app.models import User
    from app.services.employees import EmployeeService
    await register(db, 10005)
    rows = [['Тест', 'Примеров', None, 1, 1, None, None, None, '02.01.2027', None, '10005']]
    _, _, errors, token = await call(db, 'preview', 10001, content(rows))
    assert not errors
    await call(db, 'confirm', 10001, token)
    async with db.sessions() as session:
        assert (await session.scalar(select(User).where(User.telegram_id == 10005))).employee_id
        assert (await session.scalar(select(Employee))).hired_on == date(2027, 1, 2)
    rows = [['Второй', 'Примеров', None, 2, 1], ['Третий', 'Примеров', None, 3, 1]]
    _, _, _, token = await call(db, 'preview', 10001, content(rows))
    original = EmployeeService.create
    count = 0

    async def failing_create(self, *args, **kwargs):
        nonlocal count
        count += 1
        if count == 2:
            raise InvalidAction
        return await original(self, *args, **kwargs)
    monkeypatch.setattr(EmployeeService, 'create', failing_create)
    with pytest.raises(InvalidAction):
        await call(db, 'confirm', 10001, token)
    async with db.sessions() as session:
        assert await session.scalar(select(func.count()).select_from(Employee)) == 1
        assert (await session.scalar(select(EmployeeImport).where(EmployeeImport.consumed_at.is_(None)))).payload
