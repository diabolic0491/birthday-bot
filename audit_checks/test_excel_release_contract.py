"""Opt-in release probes using the existing isolated PostgreSQL fixture.

Run explicitly with pytest audit_checks; the normal CI suite remains unchanged.
These assertions describe the documented behavior and fail on the audited revision.
"""

from datetime import date

from sqlalchemy import insert

from app.excel import MAX_ROWS, UPDATE_HEADERS, workbook_bytes
from app.models import Employee
from tests.conftest import db  # noqa: F401 - shared isolated database fixture
from tests.test_admin_v2 import excel
from tests.test_employees import create


async def test_update_import_can_clear_hire_date(db):
    employee = await create(db, hired_on=date(2020, 1, 15))
    row = {header: None for header in UPDATE_HEADERS}
    row.update(id=employee.id, ревизия=employee.version, очистить="дата_приёма")
    content = workbook_bytes(UPDATE_HEADERS, [list(row.values())])

    preview = await excel(db, "preview_review", 10001, content, mode="update")
    assert preview["valid"] == 1, preview["errors"]
    await excel(db, "confirm", 10001, preview["token"])
    updated = await db.employees("get", 10001, employee.id, private=True)
    assert updated.hired_on is None


async def test_compatible_export_does_not_offer_an_unimportable_workbook(db):
    async with db.sessions.begin() as session:
        await session.execute(
            insert(Employee),
            [
                dict(first_name=f"Пример{i}", last_name="Тестов", birth_day=1, birth_month=1)
                for i in range(MAX_ROWS + 1)
            ],
        )

    from app.excel import ExcelError, read_employees

    try:
        content = await excel(db, "export", 10001, "employees", compatible=True)
    except ExcelError:
        # A controlled size rejection is also acceptable: the user can narrow the filter.
        return
    assert len(read_employees(content, mode="update")) == MAX_ROWS + 1


async def test_compatible_export_exact_limit_and_resume_clear(db):
    async with db.sessions.begin() as session:
        await session.execute(insert(Employee), [
            dict(first_name=f'Пример{i}', last_name='Предел', birth_day=1, birth_month=1)
            for i in range(MAX_ROWS)
        ])
    from app.excel import read_employees
    content = await excel(db, 'export', 10001, 'employees', compatible=True)
    assert len(read_employees(content, mode='update')) == MAX_ROWS
    employee = await create(db, hired_on=date(2020, 1, 15))
    row = {header: None for header in UPDATE_HEADERS}
    row.update(id=employee.id, ревизия=employee.version, очистить='дата_приёма')
    await excel(db, 'preview_review', 10001, workbook_bytes(UPDATE_HEADERS, [list(row.values())]), mode='update')
    review = await excel(db, 'resume_review', 10001)
    await excel(db, 'confirm', 10001, review['token'])
    assert (await db.employees('get', 10001, employee.id, private=True)).hired_on is None
