# Приёмка BirthdAI Mini App

Работа в feature/miniapp от develop, PR #10. Реальные Telegram iOS/Android/Desktop/Web,
рабочий HTTPS и окончательная приёмка владельца **не проверены**. Релиз не публиковался.
Синтетический Playwright bridge не считается проверкой реального клиента.

| Фаза | Реализация / автоматическая проверка | Ручная приёмка |
|---|---|---|
| M0 | Аудит сервисов, mapping, tokens, wireframes всех E/S экранов | Ожидается |
| M1 | HMAC/session, собственные API, additive 0009, epoch/rate/replay/idempotency | Ожидается |
| M2 | E01–E05, тема/bridge, own profile/wishes с preview/version | Ожидается |
| M3 | S01–S06, сотрудники/архив/пожелания/приглашение/связь | Ожидается |
| M4 | S07–S15, календарь/события/settings/access/Excel/journal, bot entry | Ожидается |
| M5 | Compose/API/web, CI, security/axe/visual, инструкция; итоговый CI проверяется в PR | Не завершена до ручной приёмки |

## Фактические проверки

- Полная pytest регрессия: **557 passed**, включая существующий бот, миграции и
  backup/restore на отдельной PostgreSQL 16. После добавления preview/ещё трёх
  сценариев — **18 passed** профильного набора модулей/границ/entry. Финальный полный прогон после
  deep-link entry: **561 passed** с backup/restore; CI запускает весь актуальный набор.
- `compileall`, `npm ci` (0 audit vulnerabilities), TypeScript/lint, **8 Vitest**, build
  проходят. Проверка public bundle не находит test entry/credential/preview/sourcemaps.
- **22 Playwright** прошли при создании эталонов: employee/staff, настоящий API/PG,
  создание сотрудника/события, уведомления, Excel download+preview+confirm, role/dirty/
  offline, axe WCAG A/AA. **24 Playwright passed** при финальном последовательном прогоне без обновления
  эталонов, включая global-state снимки. CI повторяет весь актуальный набор.
- Compose config и сборка API/web успешны; отдельный synthetic validation project
  поднял db/migrate/api/web **без бота**. Alembic upgrade повторный/check успешны,
  health/config 200, anonymous me 401, collections 404, CSP/no-cache/referrer проверены.
- Единственная ошибка axe была в исходном secondary-on-bg: 4.47:1. Palette tokens
  сохранены, muted text получает небольшой mix с text (fallback text для старых
  клиентов), повторный axe в обеих темах успешен.
- Один повтор browser-regression прерван ошибочно параллельным npm ci
  (удалён загружавшийся Playwright module), другой встретил общий advisory lock
  одновременно работавшего pytest. Это ошибки организации локального запуска:
  финальный browser-прогон выполнен после pytest/npm ci: 24 passed, без обновления эталонов.
  CI jobs используют разные PostgreSQL services и не делят advisory locks.

## Снимки и визуальные ограничения

`artifacts/miniapp/index.html` / manifest содержат фактические E01–E05, S01–S14,
S15 confirmation/global states в обеих темах: **62 снимка**, только синтетические данные.
CI artifact `miniapp-synthetic-screens-and-report` содержит галерею и HTML report.
16 representative baseline PNG хранятся в `frontend/tests/e2e/visual`: wishes/profile,
light/dark 320/390/430/1280; относительная дата profile замаскирована для стабильности.
Календарь дополнительно проверен 360/768, narrow-режим не имеет horizontal overflow.

Просмотрены реальные изображения E02 light, E05 dark, S07 light, S10 dark; итоговую
визуальную приёмку всех экранов проводит владелец. Исходник аватарки не передан:
вместо 3D используются собственные нейтральные SVG, прямо разрешённые ТЗ. Это
**замена**, а не готовые согласованные 3D-ассеты. Системный шрифт — разрешённый
fallback Inter. Основной JS chunk ~515 KB / 160 KB gzip: build выдаёт предупреждение
500 KB, функциональной ошибки нет; staff/calendar/settings разделены lazy chunks.

## Чек-лист владельца (каждый пункт пока не отмечен)

Отдельный бот и synthetic Compose project по MINI_APP_RUN.md. Зафиксировать дату,
commit PR, реальные версии доступных клиентов. Непроверенные платформы не считать
пройденными.

| Клиент | Light / Dark | Клавиатура / safe-area / Back | Clipboard / download | Результат |
|---|---|---|---|---|
| Telegram iOS | ☐ / ☐ | ☐ | ☐ | Не проверен |
| Telegram Android | ☐ / ☐ | ☐ | ☐ | Не проверен |
| Telegram Desktop | ☐ / ☐ | ☐ | ☐ | Не проверен |
| Telegram Web | ☐ / ☐ | ☐ | ☐ | Не проверен |

- ☐ Неизвестный аккаунт получает отказ без регистрации. Launch из group/channel
  не даёт доступ. Вне Telegram только статическая точка входа.
- ☐ Приглашение в чате → новый employee → заполнить профиль в WebView без года;
  проверить 29.02, неверную дату, preview/исправить/сохранить. Закрыть до сохранения,
  открыть заново; новое приглашение не требуется. Повторный /start не сбрасывает права.
- ☐ Employee видит только пожелания/профиль. Никаких коллег, календаря, уведомлений,
  групп и сборов, включая старые buttons и прямые API/callback обращения.
- ☐ Пожелание одним текстом без цены/ссылки. Добавить URL/0 BYN, очистить optional,
  редактировать/удалить с подтверждением. Повтор Save не создаёт дубликат.
- ☐ Dirty back/close спрашивает; отмена сохраняет черновик. Offline/ошибка сохраняет
  поля, Retry работает. 401 очищает память, 403 возвращает к разрешённым данным.
- ☐ Изменить карточку/пожелание в боте и увидеть refetch WebView; затем наоборот.
  Конфликт версии не перезаписывает данные, явное перечитывание и новый preview.
- ☐ Staff четыре таба. Ближайшие/месяц/summary; поиск и архив сохраняются при возврате.
  Карточка/пожелания, create/edit, служебные optional, last-admin protection,
  архив/восстановить/удалить и link по существующим правилам.
- ☐ Приглашение admin: роль/карточка/TTL → preview → ссылка один раз; copy/fallback,
  отзыв, истечение/повторное погашение. Secret link не появляется в URL/cache/log.
- ☐ Календарь: месяц/стрелки/Сегодня, понедельник первый, день/месяц, фильтры,
  рабочие дни/29.02, переходы в сотрудника/событие. Узкий 320 не прокручивается по X.
- ☐ Событие: создать/изменить/preview/отменить, ежегодно, время/место,
  допустимые ответственный/аудитория/интервалы. Нет групп и денежных сценариев.
- ☐ Личные уведомления только назначенному staff после личного /start. Назначение
  employee запрещено. Role/archive/unlink отзывает сессии, старый токен не оживает
  при restore. Сам /start/restore не возвращает отозванное назначение.
- ☐ Единственный scheduler. Перезапуск не создаёт повторных уведомлений; при
  неопределённом результате Telegram API абсолютная exactly-once не обещается.
  Реальные тестовые напоминания только synthetic staff, карточка/пожелания из
  старого notification callback открываются, сборы остаются закрыты.
- ☐ Admin schedule/workdays/access/recipients/journal; manager не получает admin
  разделы/экспорты. Личный профиль staff доступен только при собственной связи.
- ☐ Excel: шаблон, .xlsx ≤2 МБ/1000 строк/1 лист, ошибки строк/формулы/дубли,
  preview/confirm/cancel/resume/TTL/чужой actor. Admin employees/events/calendar export,
  manager только template/import. Проверить download на каждом клиенте;
  при запрете blob — приватный Excel-диалог бота, не публичный файл.
- ☐ Отключение MINIAPP_ENABLED, chat fallback, сброс старого MenuButton в BotFather;
  история, очередь, денежные записи сохраняются. Без downgrade/удаления volumes.

## Решение

Ручная приёмка владельца: **ожидается**. Постоянный HTTPS, рабочее переключение,
замена SVG на согласованные 3D и публикация финального релиза — отдельное решение.
