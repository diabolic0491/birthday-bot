"""Bounded XLSX parsing and safe cell serialization."""
from datetime import date, datetime
from decimal import Decimal
from io import BytesIO
from itertools import chain
import re
from zipfile import ZipFile

from defusedxml.ElementTree import iterparse

from openpyxl import Workbook, load_workbook
from openpyxl.cell import WriteOnlyCell

from app.services.access import InvalidAction

MAX_BYTES = 2 * 1024 * 1024
MAX_EXPANDED = 10 * 1024 * 1024
MAX_ROWS = 1000
HEADERS = ('имя', 'фамилия', 'отчество', 'день', 'месяц', 'год', 'отдел',
           'должность', 'дата_приёма', 'комментарий', 'telegram_id')
UPDATE_HEADERS = ('id', 'ревизия', *HEADERS, 'очистить')
FIELDS = ('first_name', 'last_name', 'patronymic', 'birth_day', 'birth_month', 'birth_year',
          'department', 'position', 'hired_on', 'comment', 'telegram_id')


class ExcelError(InvalidAction):
    pass


class ExcelExportLimit(ExcelError):
    """Compatible export exceeds the import contract."""


class LimitedBuffer(BytesIO):
    def write(self, data):
        if self.tell() + len(data) > MAX_BYTES:
            raise ExcelError
        return super().write(data)


def workbook_bytes(headers, rows, *, title='Данные'):
    book = Workbook(write_only=True)
    sheet = book.create_sheet(title)
    for row in chain((headers,), rows):
        cells = []
        for value in row:
            # Financial decimals remain exact textual amounts.
            if isinstance(value, Decimal):
                value = format(value, '.2f')
            if isinstance(value, str):
                cell = WriteOnlyCell(sheet, value=value)
                cell.data_type = 's'
                cells.append(cell)
            else:
                cells.append(value)
        sheet.append(cells)
    output = BytesIO()
    book.save(output)
    if output.tell() > MAX_BYTES:
        raise ExcelError
    return output.getvalue()


def read_employees(content, *, mode="create", review=False):
    if mode not in {"create","update"}:
        raise ExcelError
    headers = HEADERS if mode=="create" else UPDATE_HEADERS
    fields = FIELDS if mode=="create" else ("id","version",*FIELDS,"clear")
    if not isinstance(content, bytes) or not 0 < len(content) <= MAX_BYTES:
        raise ExcelError
    try:
        with ZipFile(BytesIO(content)) as archive:
            members = archive.infolist()
            if (len(members) > 100 or sum(item.file_size for item in members) > MAX_EXPANDED
                    or any(item.flag_bits & 1 for item in members)):
                raise ExcelError
            # This import accepts a plain data workbook with one worksheet.
            forbidden = ('vbaProject', 'externalLink', 'embeddings/', 'activeX/')
            if any(any(part in item.filename for part in forbidden) for item in members):
                raise ExcelError
            # Bound actual coordinates before openpyxl allocates sparse rows.
            for item in members:
                if item.filename.endswith('.xml'):
                    with archive.open(item) as source:
                        for _, node in iterparse(source, events=('start',)):
                            tag = node.tag.rsplit('}', 1)[-1]
                            if tag == 'row' and not 1 <= int(node.attrib.get('r', '0')) <= MAX_ROWS + 1:
                                raise ExcelError
                            if tag == 'c':
                                coordinate = node.attrib.get('r', '')
                                if not re.fullmatch((r'[A-K][1-9][0-9]{0,3}' if mode=='create' else r'[A-N][1-9][0-9]{0,3}'), coordinate):
                                    raise ExcelError
                                if int(coordinate[1:]) > MAX_ROWS + 1:
                                    raise ExcelError
        book = load_workbook(BytesIO(content), read_only=True, data_only=False, keep_links=False)
        try:
            if len(book.worksheets) != 1:
                raise ExcelError
            sheet = book.worksheets[0]
            # Do not trust declared dimensions to truncate hidden trailing data.
            sheet.reset_dimensions()
            rows = []
            for index, cells in enumerate(sheet.iter_rows(), start=1):
                if index > MAX_ROWS + 1 or len(cells) > len(headers):
                    raise ExcelError
                if any(cell.data_type in ('f', 'e') for cell in cells):
                    raise ExcelError
                values = [cell.value for cell in cells]
                values += [None] * (len(headers) - len(values))
                if index == 1:
                    if tuple(values) != headers:
                        raise ExcelError
                    continue
                if all(value is None for value in values):
                    continue
                data = {}
                try:
                    for field, value in zip(fields, values):
                        if value is None:
                            continue
                        if field == 'telegram_id' and isinstance(value, str) and re.fullmatch('[0-9]{1,19}', value):
                            value = int(value)
                        if field in ('id','version','birth_day', 'birth_month', 'birth_year', 'telegram_id'):
                            if type(value) is not int:
                                raise ExcelError
                        elif field == 'hired_on':
                            if isinstance(value, datetime):
                                value = value.date()
                            if type(value) is date:
                                value = value.isoformat()
                            else:
                                value = datetime.strptime(value, '%d.%m.%Y').date().isoformat()
                        elif not isinstance(value, str) or len(value) > 1000:
                            raise ExcelError
                        data[field] = value
                except (ExcelError,ValueError,TypeError):
                    if not review: raise ExcelError from None
                    data={"_error":"Неверный тип или формат ячейки."}
                rows.append((index, data))
            if not rows:
                raise ExcelError
            return rows
        finally:
            book.close()
    except ExcelError:
        raise
    except Exception:
        # Never echo parser exception text or workbook contents.
        raise ExcelError from None
