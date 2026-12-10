# Аудит интерфейса перед FSM

Проверено по коду develop c4ea0ea. Инвентаризация включает app/keyboards.py,
employee_views.py и все routers в app/handlers. Командный интерфейс сохранён
для регрессии. Матрица описывает исходное поведение перед переработкой.

| Точка входа / callback | Роли | Обработчик | Исходное действие | Требуемый диалог |
|---|---|---|---|---|
| Главное меню, menu:home | все авторизованные | access | Меню по роли | Ближайший ДР, доступные разделы, прерывание черновика |
| Управление доступом, menu:access | admin | access | Справка | Пользователи, роли, блокировка, приглашения и отзыв |
| Сотрудники, emp:list:status:page | admin/manager | employees | Список, фильтры, страницы | Поиск обычным текстом и выбор карточки |
| Добавить, emp:add | admin/manager | employees | Справка | Последовательные вопросы и предпросмотр |
| Карточка, emp:card:id | admin/manager | employees | Карточка | Сохранить проверки |
| Редактировать, emp:edit:id | admin/manager | employees | Синтаксис команды | Поле, значение, подтверждение, конфликт версии |
| Архив/восстановить, emp:archive/restore:id | staff с ограничениями | employees | Сразу изменяет | Подтверждение |
| Удаление, emp:delete:id, confirm/cancel:token | admin | employees | Существующее подтверждение TTL/версии | Сохранить DB-подтверждение |
| Коллеги, wish:directory:page | все авторизованные | wishlists | Поиск командами, страницы кнопками | Поиск текстом |
| Мой/список, wish:own/list:employee:page | все авторизованные | wishlists | Список с действиями | Добавить и редактировать через вопросы |
| Позиция, wish:card:id | все авторизованные | wishlists | Карточка, URL-кнопка | Сохранить приватность и отключение previews |
| Добавить/редактировать, wish:help/edit:id | владелец/staff | wishlists | Справка | Предмет, ссылка, цена, валюта и предпросмотр |
| Удаление, wish:delete:id | владелец/staff | wishlists | Сразу удаляет | Подтверждение |
| Сборы, collect:list:status:page | авторизованные, birthday-deny | collections | Видимый список и страницы | Создание, фильтры и действия кнопками |
| Карточка/участники/история/аудит, collect:card/members/history/audit:id:page | по сервисным правам | collections | Разрешённые данные | Выбор участника и операции с подтверждением |
| collect:optout/join/close/archive/remind:id | по сервисным правам | collections | Действия через общую ветку | Явное подтверждение изменений и отправки |
| collect:help | авторизованные | collections | Справка | Создать/редактировать сбор, деньги и расходы |
| Календарь, calendar:menu | все авторизованные | calendar | Справка | Месяцы, даты, фильтры, ДР, сводки |
| События | staff | calendar | Только команды | Создание, поле редактирования, отмена |
| Уведомления, notify:menu | все авторизованные | reminders | Справка | Личные переключатели и сохранение |
| Общие настройки/группы/рабочие дни/журнал | admin | reminders | Только команды | Выбор, ввод свободных значений и подтверждение |
| Excel, excel:menu | staff | excel | Справка | Шаблон, ожидание документа, тип экспорта |
| excel:confirm/cancel:token | инициатор staff | excel | Существующий DB-запрос TTL | Сохранить текущие подтверждения |
| Неизвестный callback/текст | по текущим правам | access | Ошибка/главное меню | Отдельная обработка устаревшей кнопки и активного черновика |

## Команды расширенного использования

- Access: start, menu, invite, revoke, role, access.
- Employees: employees, employee, employee_add, employee_edit.
- Wishlists: wishlist, wishlists, wish, wish_add, wish_add_for, wish_edit, wish_delete.
- Collections: collections, collection, collection_add, collection_edit, collection_pay,
  collection_refund, collection_member, collection_optout, collection_join,
  collection_members, collection_history, collection_audit, collection_remind,
  collection_close, collection_archive, audit.
- Calendar: calendar, upcoming, summary, event, event_add, event_edit, event_cancel.
- Reminders: notifications, notify_config, notify_group, notify_recipients,
  workday, workdays, notification_log.
- Excel: excel_template, excel_import, excel_export, excel_confirm, excel_cancel.

## Общие ограничения

Личный чат и актуальная роль проверяются на каждом шаге и перед записью.
FSM хранит черновик, сервисы владеют бизнес-правилами.
Денежные операции, очередь и существующие DB-подтверждения сохраняются.
Приёмка всей UX-задачи остаётся открытой до проверки всех сценариев и владельцем.
