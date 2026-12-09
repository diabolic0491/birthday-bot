# Архитектура
Python 3.12, aiogram 3 (long polling), PostgreSQL 16, SQLAlchemy async, asyncpg, Docker Compose. Далее Alembic, APScheduler, openpyxl.
Планируемые слои: routers/keyboards/states -> services (права и бизнес-правила) -> repositories -> PostgreSQL. Отдельный scheduler вызывает сервис уведомлений; даты форматируются централизованно.
Планируемые таблицы: employees, users, invitations, departments, events, collections, collection_participants, contribution_transactions, reminder_settings, recipient_chats, nonworking_days, notification_logs, audit_logs. Суммы NUMERIC, уникальные ключи для получателя/события/даты/типа уведомления. Проверка доступа и конфиденциальности в сервисах, не только кнопках.
Сейчас реализованы только стартовый polling, проверка ID администратора, проверка соединения с БД и функции дат. Миграции и бизнес-модели ещё не реализованы.
