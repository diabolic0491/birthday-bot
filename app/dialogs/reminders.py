from datetime import datetime
from zoneinfo import ZoneInfo

from aiogram.types import InlineKeyboardMarkup

from app.dates import format_date
from app.dialogs.core import DialogConflict, Field, button
from app.dialogs.collections import parse_day
from app.services.access import InvalidAction
from app.services.reminders import ReminderService


class PersonalForm:
    title = 'Личные уведомления'
    fields = (
        Field('enabled', 'Состояние', 'Включить личные уведомления?', choices=True),
        Field('days', 'Интервалы', 'Выберите интервалы и нажмите «Готово».', choices=True, multiple=True),
        Field('extra', 'Рабочий день', 'Добавить напоминание в последний рабочий день перед выходным?', choices=True),
    )

    async def authorize(self, session, actor_id, private, draft=None):
        await ReminderService(session).authorize(actor_id, private)

    async def initial(self, session, actor_id, private, target):
        row = await ReminderService(session).personal(actor_id, private=private)
        return dict(enabled='on' if row.enabled else 'off', days=list(map(str, row.days)),
                    extra='on' if row.extra_workday else 'off'), None

    async def options(self, session, actor_id, draft, field):
        if field.key == 'days':
            return [('7', 'За 7 дней'), ('3', 'За 3 дня'), ('1', 'За 1 день'), ('0', 'В день рождения')]
        return [('on', 'Да'), ('off', 'Нет')]

    async def validate(self, session, draft, field, value):
        return {**draft['values'], field.key: value}

    async def preview(self, session, draft):
        values = draft['values']
        return (f'Личные уведомления — {"включены" if values["enabled"] == "on" else "выключены"}\n'
                f'Интервалы — {", ".join(values["days"]) or "нет"}\n'
                f'Рабочий день — {"да" if values["extra"] == "on" else "нет"}')

    async def save(self, session, actor_id, draft):
        values = draft['values']
        await ReminderService(session).personal(actor_id, private=True, enabled=values['enabled'] == 'on',
                                                days=list(map(int, values['days'])), extra=values['extra'] == 'on')
        return 'Настройки уведомлений сохранены.', InlineKeyboardMarkup(inline_keyboard=[[button('Уведомления', 'notify:menu')]])


class SettingsForm:
    title = 'Общие настройки уведомлений'
    fields = (
        Field('timezone', 'Часовой пояс', 'Введите часовой пояс. Например, Europe/Minsk.'),
        Field('clock', 'Время', 'Введите время отправки ЧЧ:ММ. Например, 09:00.'),
        Field('policy', '29 февраля', 'Выберите правило 29 февраля для невисокосного года.', choices=True),
    )
    review_first = True

    async def authorize(self, session, actor_id, private, draft=None):
        await ReminderService(session).authorize(actor_id, private, admin=True)

    async def initial(self, session, actor_id, private, target):
        settings = await ReminderService(session).configure(actor_id, private=private)
        values = dict(timezone=settings.timezone, clock=f'{settings.send_hour:02}:{settings.send_minute:02}', policy=settings.leap_policy)
        return values, values.copy()

    async def options(self, session, actor_id, draft, field):
        return [('feb28', '28 февраля'), ('mar1', '1 марта')]

    async def validate(self, session, draft, field, value):
        if field.key == 'timezone':
            ZoneInfo(value)
        if field.key == 'clock':
            datetime.strptime(value, '%H:%M')
        return {**draft['values'], field.key: value}

    async def preview(self, session, draft):
        values = draft['values']
        return f'Часовой пояс — {values["timezone"]}\nВремя — {values["clock"]}\n29 февраля — {"28 февраля" if values["policy"] == "feb28" else "1 марта"}'

    async def save(self, session, actor_id, draft):
        service = ReminderService(session)
        await service.access_repo.lock_changes()
        current, _ = await self.initial(session, actor_id, True, None)
        if current != draft['snapshot']:
            text = 'Настройки изменились. Проверьте актуальные значения.\n' + await self.preview(session, {'values': current})
            raise DialogConflict((text, InlineKeyboardMarkup(inline_keyboard=[[button('Открыть настройки', 'ux:form:settings:0')]])))
        values = draft['values']
        clock = datetime.strptime(values['clock'], '%H:%M')
        await service.configure(actor_id, private=True, timezone=values['timezone'],
                                hour=clock.hour, minute=clock.minute, policy=values['policy'])
        return 'Общие настройки сохранены.', InlineKeyboardMarkup(inline_keyboard=[[button('Настройки', 'ux:settings::0')]])


class WorkdayForm(SettingsForm):
    title = 'Рабочий календарь'
    review_first = False
    fields = (
        Field('day', 'Дата', 'Введите дату ДД.ММ.ГГГГ.'),
        Field('working', 'Тип дня', 'Выберите тип дня.', choices=True),
    )

    async def initial(self, session, actor_id, private, target):
        await self.authorize(session, actor_id, private)
        return {}, None

    async def options(self, session, actor_id, draft, field):
        return [('on', 'Рабочий'), ('off', 'Нерабочий'), ('reset', 'Обычный календарь')]

    async def validate(self, session, draft, field, value):
        if field.key == 'day':
            parse_day(value)
        return {**draft['values'], field.key: value}

    async def preview(self, session, draft):
        return f'{format_date(parse_day(draft["values"]["day"]))}\nТип — ' + {'on': 'рабочий', 'off': 'нерабочий', 'reset': 'обычный календарь'}[draft['values']['working']]

    async def save(self, session, actor_id, draft):
        values = draft['values']
        await ReminderService(session).workday(actor_id, parse_day(values['day']),
                                               {'on': True, 'off': False, 'reset': None}[values['working']], private=True)
        return 'Календарь обновлён.', InlineKeyboardMarkup(inline_keyboard=[[button('Настройки', 'ux:settings::0')]])


class GroupForm(PersonalForm):
    review_existing = True
    title = 'Разрешённая группа'
    fields = (
        Field('chat_id', 'Группа', 'Перешлите сообщение из группы или введите её отрицательный ID. Сначала добавьте бота в группу. Если Telegram скрывает источник, попросите ID у администратора группы.'),
        *PersonalForm.fields,
    )

    def fields_for(self, draft):
        return PersonalForm.fields if draft['target'] is not None else self.fields

    def input_value(self, event, field):
        if field.key == 'chat_id':
            if event.chat_shared:
                return str(event.chat_shared.chat_id)
            chat = getattr(event.forward_origin, 'chat', None)
            if chat:
                return str(chat.id)
        return event.text

    async def authorize(self, session, actor_id, private, draft=None):
        await ReminderService(session).authorize(actor_id, private, admin=True)

    async def initial(self, session, actor_id, private, target):
        await self.authorize(session, actor_id, private)
        if target:
            row = await ReminderService(session).repo.recipient(target)
            if row:
                values = dict(chat_id=str(target), enabled='on' if row.enabled else 'off',
                              days=list(map(str, row.days)), extra='on' if row.extra_workday else 'off')
                return values, values.copy()
            raise InvalidAction
        return {'days': ['7', '3', '1', '0'], 'extra': 'on', 'enabled': 'on'}, None

    async def validate(self, session, draft, field, value):
        values = {**draft['values'], field.key: value}
        if field.key == 'chat_id':
            identifier = int(value)
            if not -(2**63) <= identifier < 0:
                raise InvalidAction
            from aiogram.exceptions import TelegramAPIError
            try:
                chat = await session.info['bot'].get_chat(identifier)
            except TelegramAPIError:
                raise InvalidAction from None
            if chat.type not in ('group', 'supergroup'):
                raise InvalidAction
            values['chat_title'] = getattr(chat, 'title', None) or value
        return values

    async def preview(self, session, draft):
        return (f'Группа — {draft["values"].get("chat_title") or draft["values"]["chat_id"]}\nРазрешить указанной группе уведомления? Проверьте, что это нужная группа.\n'
                + await super().preview(session, draft))

    async def save(self, session, actor_id, draft):
        from aiogram.exceptions import TelegramAPIError
        values = draft['values']
        chat_id = int(values['chat_id'])
        if values['enabled'] == 'on':
            bot = session.info['bot']
            try:
                me = await bot.get_me()
                chat = await bot.get_chat(chat_id)
                member = await bot.get_chat_member(chat_id, me.id)
            except TelegramAPIError:
                raise InvalidAction from None
            if (chat.type not in ('group', 'supergroup') or member.status not in ('administrator', 'member', 'creator')
                    or member.status == 'member' and (not chat.permissions or not chat.permissions.can_send_messages)):
                raise InvalidAction
        if draft['target'] is not None:
            service = ReminderService(session)
            await service.access_repo.lock_changes()
            current, _ = await self.initial(session, actor_id, True, draft['target'])
            if current != draft['snapshot']:
                raise DialogConflict(('Разрешение группы изменилось. Проверьте актуальные настройки.',
                                      InlineKeyboardMarkup(inline_keyboard=[[button('Открыть', f'ux:group:{draft["target"]}:0')]])))
        await ReminderService(session).group(actor_id, chat_id, values['enabled'] == 'on',
                                              list(map(int, values['days'])), values['extra'] == 'on', private=True)
        return 'Разрешение группы сохранено.', InlineKeyboardMarkup(inline_keyboard=[[button('Получатели', 'ux:recipients::0')]])
