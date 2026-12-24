from datetime import datetime

from aiogram.types import BufferedInputFile, InlineKeyboardMarkup

from app.dialogs.core import Field, button
from app.dialogs.collections import parse_day
from app.services.calendar import CalendarService
from app.services.excel import ExcelService


class MonthExportForm:
    submit_label = 'Скачать'
    title = 'Экспорт календаря'
    fields = (Field('month', 'Месяц', 'Введите месяц ММ.ГГГГ. Например, 12.2026.'),)

    async def authorize(self, session, actor_id, private, draft=None):
        await ExcelService(session).authorize(actor_id, private, export=True)

    async def initial(self, session, actor_id, private, target):
        await self.authorize(session, actor_id, private)
        return {}, None

    async def validate(self, session, draft, field, value):
        datetime.strptime(value, '%m.%Y')
        return {'month': value}

    async def preview(self, session, draft):
        return f'Выгрузить календарь за {draft["values"]["month"]}?'

    async def save(self, session, actor_id, draft):
        data = await ExcelService(session).export(actor_id, 'calendar', private=True,
                                                  month=datetime.strptime(draft['values']['month'], '%m.%Y').date())
        return BufferedInputFile(data, filename='calendar.xlsx'), None


class DayForm(MonthExportForm):
    submit_label = 'Открыть'
    title = 'Выбор даты'
    fields = (Field('day', 'Дата', 'Введите дату ДД.ММ.ГГГГ.'),)

    async def authorize(self, session, actor_id, private, draft=None):
        await CalendarService(session).reminders.authorize(actor_id, private)

    async def validate(self, session, draft, field, value):
        parse_day(value)
        return {'day': value}

    async def preview(self, session, draft):
        from app.dates import format_date
        return 'Открыть календарь на ' + format_date(parse_day(draft['values']['day'])) + '?'

    async def save(self, session, actor_id, draft):
        day = parse_day(draft['values']['day'])
        _, _, total, entries = await CalendarService(session).view(actor_id, private=True, mode='day', day=day)
        rows = [[button('Другую дату', 'ux:form:calendar_day:0'), button('Календарь', 'calendar:menu')]]
        if total > 5:
            rows.append([button('Следующая страница', f'ux:day:{day:%Y%m%d}_all:1')])
        return '\n'.join(entry.line() for entry in entries) or 'На выбранную дату событий нет.', InlineKeyboardMarkup(inline_keyboard=rows)


class MonthViewForm(MonthExportForm):
    title = 'Выбор месяца'
    submit_label = 'Открыть'

    async def authorize(self, session, actor_id, private, draft=None):
        await CalendarService(session).reminders.authorize(actor_id, private)

    async def save(self, session, actor_id, draft):
        day = datetime.strptime(draft['values']['month'], '%m.%Y').date()
        _, _, _, entries = await CalendarService(session).view(actor_id, private=True, day=day)
        return ('\n'.join(entry.line() for entry in entries) or 'В этом месяце событий нет.',
                InlineKeyboardMarkup(inline_keyboard=[[button('Открыть календарь месяца', f'ux:calendar:{day:%Y%m%d}_all:0')]]))
