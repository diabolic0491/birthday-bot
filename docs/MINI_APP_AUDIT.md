# M0 — инвентаризация BirthdAI Mini App

Основа: develop 60017d9, UX v2 принят в PR #9. Проверка Telegram-клиентов ещё
не является полной ручной приёмкой. Этот аудит описывает адаптеры существующих
use cases, а не новый доменный слой. API не создаёт пользователей и не запускает
планировщик, bootstrap или polling.

| Группа маршрутов / экраны | Общий сервис | Доступ | Проверки |
|---|---|---|---|
| auth, me | AccessService.require | зарегистрированный активный, личный launch | подпись, TTL, replay, epoch, logout |
| me/profile / E01,E05,S14 | ProfileService.get/save | только собственная связь, onboarding employee | whitelist, версия, одна карточка, повтор Save |
| me/wishes / E02–E04 | WishlistService | только свой employee_id даже для staff | UUID request, null/0, revision, URL, IDOR |
| overview/birthdays/summary / S01,S02 | CalendarService + даты + EmployeeService | staff | staff recheck, ближайшая дата, пагинация |
| employees / S03–S05 | EmployeeService | staff; link/delete admin | версия, архив, last admin, DB delete token |
| wishes сотрудника / S04 | WishlistService | staff, проверка employee↔wish | IDOR и revision |
| invitations/users / S06,S11 | AccessService + DialogChoiceRepository | admin | роль, TTL, отзыв, неопределённая выдача без plaintext replay |
| calendar/events / S07–S09 | CalendarService | staff | аудитория только eligible staff, version/cancel |
| notifications / S10,S12 | ReminderService | назначенный staff, глобальные настройки admin | started_at не симулировать; группы запрещены |
| Excel / S13 | ExcelService | импорт staff, экспорт admin | private blob, лимит, TTL, initiator, подтверждение |
| journal/audit / S15 | ReminderService.journal, AuditService | admin | отсутствие финансовых строк/секретов |

## Необходимые адаптации

Существующие сервисы не требуют Telegram Message: API передаёт серверный actor_id
и private=True только после проверки подписанного личного контекста. Actor/роль
не берутся из JSON клиента. API-DTO — отдельная проекция, ORM не сериализуется целиком.
ProfileService.save уже содержит optimistic version и блокировку. WishlistItem имеет
updated_at; он будет revision API. CorporateEvent требует additive version для
защиты одновременного изменения из веб и чата. Отсутствующего description у события
не будет: текущий контракт поддерживает только location, starts_at и другие поля ТЗ.

Сессии: 256-bit opaque, SHA-256 в PostgreSQL, 30 минут. User access epoch
увеличивается при изменении доступа/привязки/архива, чтобы прежняя сессия не оживала
после восстановления роли. Дополнительно require проверяется на каждом запросе и
в вызываемом сервисе. Новые таблицы для sessions, ограниченного replay, rate buckets
и actor/operation/UUID идемпотентности; никаких изменений исторических денег.

Общий planner, вызываемый ProfileService при пересчёте дат, только сохраняет
намерения в БД; API не создаёт второй scheduler. Бизнес-сервис остаётся общим.
Секретные приглашения, deletion/import tokens не помещаются в replay JSON.
Повтор при неопределённой выдаче ведёт к списку/новому явному подтверждению.

## Визуальный контракт

Токены: frontend/src/styles/tokens.css. Системный шрифт как разрешённый fallback,
никакого внешнего CDN шрифта. Контурные Lucide, один основной CTA, employee 2 tabs,
staff 4 tabs. Нет исходника согласованной аватарки: используются собственные
нейтральные векторные подарок/торт, замена 3D отмечается при приёмке.
Wireframes всех экранов: miniapp/wireframes.html (синтетика, только документация).
Итоговые снимки должны сниматься с реализованного интерфейса E2E runner, а не
с этого wireframe. Никаких preview-данных/логина в production bundle.

Официальная проверка: https://core.telegram.org/bots/webapps#validating-data-received-via-the-mini-app
HMAC включает все поля кроме hash (в том числе signature, если присутствует);
Ed25519 third-party алгоритм отдельно не используется. Strict parsing и проверка
user выполняются после constant-time HMAC; launch group/channel отвергается.
Vite совместим с локальным Node 22.22.1 (требование 22.12+ проверено в vite.dev/guide).

M0 завершает аудит/контракт; API, frontend и визуальная проверка относятся к M1–M5.

M3: web-адаптеры используют EmployeeService, WishlistService, AccessService и CalendarService. Даты выбранного месяца показывают выбранное наступление, а не следующий год. Archive/link возвращают минимальный результат после self-revoke, затем следующий запрос завершает сессию. Интерфейс не выводит служебные ID в обычных списках. Снимки синтетического теста — artifacts/miniapp (не production-данные).
