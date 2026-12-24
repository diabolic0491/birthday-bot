from datetime import datetime
import re

from aiogram.types import InlineKeyboardMarkup

from app.dates import format_date
from app.dialogs.core import Field, DialogConflict, button
from app.dialogs.collections import parse_day
from app.dialogs import selections
from app.services.access import InvalidAction
from app.services.calendar import CalendarService


class EventForm:
    title = 'Корпоративное событие'
    fields = (
        Field('title', 'Название', 'Введите название события.'),
        Field('starts_on', 'Дата', 'Введите дату ДД.ММ.ГГГГ.'),
        Field('starts_at', 'Время', 'Введите время ЧЧ:ММ или пропустите.', optional=True),
        Field('location', 'Место', 'Введите место или пропустите.', optional=True),
        Field('annual', 'Повтор', 'Выберите повтор.', choices=True),
        Field('responsible', 'Ответственный', 'Выберите ответственного или пропустите, чтобы назначить вас.', optional=True, choices=True, searchable=True),
        Field('recipients', 'Получатели', 'Выберите получателей. Пропустите для всех личных подписчиков.', optional=True, choices=True, multiple=True),
        Field('days', 'Интервалы', 'Выберите интервалы и нажмите «Готово».', choices=True, multiple=True),
    )

    async def authorize(self, session, actor_id, private, draft=None):
        await CalendarService(session)._staff(actor_id, private)
        if draft and draft.get('target'):
            await CalendarService(session).inspect(actor_id, draft['target'], private=private)

    async def initial(self, session, actor_id, private, target):
        await self.authorize(session, actor_id, private)
        return {}, None

    async def options(self, session, actor_id, draft, field):
        if field.key == 'annual':
            return [('once', 'Разовое'), ('annual', 'Ежегодное')]
        if field.key == 'responsible':
            return await selections.users(session, actor_id, draft, staff=True)
        if field.key == 'recipients':
            return await selections.recipients(session, actor_id, draft)
        return [('7', 'За 7 дней'), ('3', 'За 3 дня'), ('1', 'За 1 день'), ('0', 'В день события')]

    async def validate(self, session, draft, field, value):
        if field.key in ('title', 'location') and value is not None:
            if not 1 <= len(value.strip()) <= 160 or not value.isprintable():
                raise InvalidAction
        if field.key == 'starts_on':
            parse_day(value)
        if field.key == 'starts_at' and value is not None:
            if not re.fullmatch(r'\d{2}:\d{2}', value):
                raise InvalidAction
            datetime.strptime(value, '%H:%M')
        if field.key == 'recipients' and value == []:
            raise InvalidAction
        return {**draft['values'], field.key: value}

    def decode(self, draft):
        values = dict(draft['values'])
        values['starts_on'] = parse_day(values['starts_on'])
        values['starts_at'] = datetime.strptime(values['starts_at'], '%H:%M').time() if values.get('starts_at') else None
        values['annual'] = values.get('annual') == 'annual'
        if values.get('responsible') is not None:
            values['responsible'] = int(values['responsible'])
        else:
            values.pop('responsible', None)
        values['recipients'] = [int(value) for value in values['recipients']] if values.get('recipients') is not None else None
        values['days'] = [int(value) for value in values.get('days', [])]
        return values

    async def preview(self, session, draft):
        values = self.decode(draft)
        return (f'Сохранить событие «{values["title"]}»?\n{format_date(values["starts_on"])}\n'
                f'Время — {draft["values"].get("starts_at") or "не задано"}\n'
                f'Место — {values.get("location") or "не задано"}\n'
                f'Повтор — {"ежегодно" if values["annual"] else "разовое"}\n'
                f'Получатели — {"все личные" if values["recipients"] is None else len(values["recipients"])}\n'
                f'Интервалы — {", ".join(map(str, values["days"])) or "нет"}')

    async def save(self, session, actor_id, draft):
        identifier = await CalendarService(session).save(actor_id, self.decode(draft), private=True)
        return 'Событие сохранено.', InlineKeyboardMarkup(inline_keyboard=[[button('Открыть событие', f'ux:event:{identifier}:0')]])


class EventEditForm(EventForm):
    title = 'Редактирование события'
    review_first = True

    async def initial(self, session, actor_id, private, target):
        event, audience = await CalendarService(session).inspect(actor_id, target, private=private)
        responsible = await CalendarService(session).responsible_telegram_id(actor_id, target, private=private)
        values = dict(title=event.title, starts_on=event.starts_on.strftime('%d.%m.%Y'),
                      starts_at=event.starts_at.strftime('%H:%M') if event.starts_at else None,
                      location=event.location, annual='annual' if event.annual else 'once',
                      responsible=str(responsible),
                      recipients=None if event.all_private else list(map(str, audience)), days=list(map(str, event.days)))
        return values, values.copy()

    async def save(self, session, actor_id, draft):
        service = CalendarService(session)
        await service.reminders.access_repo.lock_changes()
        current, _ = await self.initial(session, actor_id, True, draft['target'])
        if current != draft['snapshot']:
            raise DialogConflict(('Событие изменилось. Проверьте актуальные данные.',
                                  InlineKeyboardMarkup(inline_keyboard=[[button('Открыть', f'ux:event:{draft["target"]}:0')]])))
        await service.save(actor_id, self.decode(draft), private=True, identifier=draft['target'])
        return 'Событие обновлено.', InlineKeyboardMarkup(inline_keyboard=[[button('Открыть', f'ux:event:{draft["target"]}:0')]])
