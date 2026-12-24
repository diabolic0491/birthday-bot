# Mini App: локальный запуск и тестовый Telegram

Реализация M0–M4 и автоматические проверки M5 находятся в PR #10. Рабочий домен,
токен и финальный релиз не подключались. Ручная приёмка остаётся обязательной.
Использовать отдельного бота, отдельный Compose project и синтетические данные.

## Требования

Docker Compose v2; для запуска инструментов на host Python 3.12,
Node 22.22.1 и npm 10.9.4 (`frontend/.nvmrc`, packageManager/lockfile).
PostgreSQL 16 остаётся общей БД bot/API **в пределах выбранного проекта**.
Не подставлять рабочий POSTGRES_DB или существующий volume в тестовый проект.

## Compose: bash

```bash
cp .env.example .env.miniapp-test
# Заполнить локально, не публикуя содержимое файла.
docker compose --env-file .env.miniapp-test -p birthdai-miniapp-test --profile miniapp config --quiet
docker compose --env-file .env.miniapp-test -p birthdai-miniapp-test --profile miniapp up --build -d web
```

## Compose: Windows PowerShell

```powershell
Copy-Item .env.example .env.miniapp-test
# Заполнить локально, не публикуя содержимое файла.
docker compose --env-file .env.miniapp-test -p birthdai-miniapp-test --profile miniapp config --quiet
docker compose --env-file .env.miniapp-test -p birthdai-miniapp-test --profile miniapp up --build -d web
```

В `.env.miniapp-test` установить:

- `APP_ENV_FILE=.env.miniapp-test` — важно: `--env-file` задаёт interpolation,
  а APP_ENV_FILE выбирает файл окружения контейнеров.
- `BOT_TOKEN` **отдельного тестового бота**, `ADMIN_TELEGRAM_IDS` владельца теста.
- Новый пароль и имя тестовой БД, например `POSTGRES_DB=miniapp_test`;
  `POSTGRES_HOST=db`, `POSTGRES_PORT=5432`.
- `MINIAPP_DISPLAY_NAME=Example Team` — нейтральное имя для синтетической среды.
  При развёртывании существующей организации явно задайте её согласованное имя в
  приватном env-файле; не публикуйте рабочий env.
- `MINIAPP_ENABLED=true`, `MINIAPP_BOT_USERNAME` без `@`,
  `MINIAPP_SESSION_MINUTES=30`, `MINIAPP_PORT=8080` (либо свободный host port).
- `MINIAPP_URL=https://...` — согласованный тестовый HTTPS адрес, без credentials,
  query/fragment; до настройки туннеля можно использовать placeholder
  `https://example.invalid`, но Telegram через него не откроется.

Команда `up ... web` поднимает только db → migrate → api → web. Она **не запускает
polling**, bootstrap и рассылки. API не создаёт admin при входе: сначала потребуется
запустить существующего бота, чтобы выполнить его штатный bootstrap.
Единственный HTTP порт — `127.0.0.1:8080`; API и PostgreSQL наружу не опубликованы.
Локальная страница вне Telegram показывает приглашение открыть чат, без demo login.

Проверки:

```bash
curl --fail http://127.0.0.1:8080/health
curl --fail http://127.0.0.1:8080/api/v1/config
docker compose --env-file .env.miniapp-test -p birthdai-miniapp-test --profile miniapp exec -T api alembic check
```

В PowerShell использовать `Invoke-WebRequest http://127.0.0.1:8080/health` и
`Invoke-RestMethod http://127.0.0.1:8080/api/v1/config`. Неавторизованный `/api/v1/me`
должен вернуть 401; отсутствие Telegram на странице не является способом входа.
Health API `/health/ready` проверяет соединение и Alembic head внутри сети Compose.

## HTTPS и тестовый бот

1. Владелец выбирает согласованный tunnel provider или тестовый HTTPS домен.
   Направить **только** HTTPS origin на `http://127.0.0.1:8080` (либо выбранный порт).
   Не открывать Docker socket, API напрямую, БД или Vite dev server. В этой работе
   реальный публичный туннель не создавался.
2. Обновить MINIAPP_URL в тестовом env и пересоздать API и бота:

   ```bash
   docker compose --env-file .env.miniapp-test -p birthdai-miniapp-test --profile miniapp up --build -d api web bot
   ```

   Команда одинакова в bash/PowerShell. Это уже запускает **тестовый** polling и
   единственный scheduler, поэтому выполнять её только с токеном тестового бота.
3. Открыть личный чат тестового бота, `/start`. Bootstrap-admin получает меню;
   приглашения по-прежнему погашаются в чате. Неизвестный WebView не регистрируется.
4. При валидном HTTPS кнопка «Открыть приложение» появляется в главном меню чата.
   `setChatMenuButton` вызывается один раз при старте polling. При необходимости
   в BotFather → `/setmenubutton` выбрать **тестового** бота, задать подпись и тот же
   HTTPS URL; Main Mini App можно настроить отдельно в BotFather. Не включать group
   launch. HMAC `initData` проверяет сервер с тем же bot token; старый запуск
   старше 5 минут нужно открыть заново, сессия живёт до 30 минут.
5. При смене tunnel URL обновить env, пересоздать api/bot и поправить BotFather.
   Перезапускать только один экземпляр polling для данного токена. Не публиковать
   URL приглашения или initData, не включать логирование bodies/Authorization.
6. Пройти [ручной чек-лист](MINI_APP_ACCEPTANCE.md). В частности, проверить HTTPS
   frame/CSP в Telegram Web, downloads/clipboard/BackButton/safe-area на реальных
   iOS/Android/Desktop. Снимки Playwright эти проверки не заменяют.

На телефоне обычный localhost компьютера недоступен. HTTPS необходим для обычного
[WebAppInfo](https://core.telegram.org/bots/api#webappinfo); запуск из меню описан в
[официальной документации](https://core.telegram.org/bots/webapps#launching-mini-apps-from-the-menu-button).

## Frontend и API без контейнеров

Для совместной отладки установить Python requirements и npm dependencies:

```bash
python -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
npm exec --yes --package=npm@10.9.4 -- npm --prefix frontend ci
.venv/bin/python -m scripts.api_schema
npm --prefix frontend run api:types
npm --prefix frontend run typecheck
npm --prefix frontend run lint
npm --prefix frontend run test
npm --prefix frontend run build
```

PowerShell: `.venv\Scripts\python.exe` вместо `.venv/bin/python`.
Для локальной API отладки задать `POSTGRES_HOST=127.0.0.1`, порт **отдельной тестовой**
PostgreSQL и MINIAPP_URL с origin Vite (`http://127.0.0.1:5173`). Выполнить
`alembic upgrade head` для тестовой БД. API:
`python -m uvicorn app.api.main:application --factory --host 127.0.0.1 --port 8001 --no-access-log --no-proxy-headers`.
В другом терминале `npm --prefix frontend run dev`. При занятом 8001 использовать
другой порт и API_PROXY_TARGET (`export API_PROXY_TARGET=http://127.0.0.1:...` в bash,
`$env:API_PROXY_TARGET='http://127.0.0.1:...'` в PowerShell).
Без реального initData production entry не даст войти. Для статической проверки
компонентов открыть `/preview.html` **только в Vite dev**; он не подключает API и
не входит в production build. Для функционального прогона использовать runner ниже.

## Автоматические браузерные проверки и снимки

```bash
export TEST_DATABASE_URL='postgresql+asyncpg://birthday_test:synthetic_test_only@127.0.0.1:55432/birthday_test'
npm --prefix frontend exec playwright install -- --with-deps chromium
npm --prefix frontend run e2e
.venv/bin/python -m scripts.miniapp_gallery
```

В PowerShell задаётся `$env:TEST_DATABASE_URL='...'`; сам тестовый API runner сейчас
запускается shell-командой для Linux/macOS, на Windows запускать Playwright через
WSL либо CI. Python/npm проверки выше поддерживают обычный PowerShell.
Использовать только БД с именем `test_*` или `*_test`. Runner создаёт случайную
схему, применяет миграции, подписывает синтетический initData и очищает **только свою
схему** при завершении. Порты 18792/18793 должны быть свободны, чужие процессы не
останавливать. Не выполнять npm ci во время Playwright. Не запускать одновременно
pytest и browser runner на одной БД: AccessRepository advisory locks действуют на
всю БД, включая разные схемы. CI jobs имеют отдельные PG services. В production
mock bridge не попадает.

Снимки всех E/S экранов — `artifacts/miniapp/index.html`, manifest рядом. В CI скачать
artifact `miniapp-synthetic-screens-and-report`, открыть index локально. В git
хранятся 16 эталонов representative employee экранов, light/dark 320/390/430/1280.
Динамическое ближайшее наступление на profile mask, прочие экраны снимаются по
фактической серверной дате; календарь дополнительно проверен 360/768. Обновлять
эталоны только после визуального просмотра: `npm --prefix frontend run e2e -- --update-snapshots`.
Axe проверяет WCAG A/AA; реальная клавиатура и screen reader — ручная приёмка.

## Эксплуатация и отключение

API/web не сохраняют bearer/initData в browser storage, logs или URLs. Nginx
ограничивает body/rate, выдаёт CSP/referrer/nosniff, HTML no-cache, API/files no-store,
hashed assets immutable. Proxy forwarding от клиента игнорируется: API IP limiter
консервативно видит proxy, а actor limiter — проверенного пользователя. Настройка
доверенного внешнего proxy/реального client IP относится к выбору постоянного
развёртывания; не включать wildcard доверие к заголовкам.

Отключение: `MINIAPP_ENABLED=false`, пересоздать bot/api; остановить web/api при
необходимости. Если MenuButton задавался ранее, сбросить его в BotFather, старые
WebView получат безопасный отказ API. История и миграция 0009 остаются, downgrade
и удаление volumes не нужны. Для тестового проекта остановка:
`docker compose --env-file .env.miniapp-test -p birthdai-miniapp-test --profile miniapp down`
**без `-v`**. Данные не удаляются.

Перед миграцией реальной БД: сохранить/проверить backup по OPERATIONS.md, остановить
старый polling/scheduler, согласовать рабочее переключение. Тестовый volume
`birthdai-miniapp-validation_postgres_data` содержит только синтетику и оставлен
после проверки; удаление volumes требует отдельного решения владельца.
