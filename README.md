# Birthday Bot
Стартовый каркас внутреннего Telegram-бота. Не готов к эксплуатации.

## Запуск (Windows PowerShell)
1. Создать бота через @BotFather и получить токен. Не публиковать токен.
2. `Copy-Item .env.example .env`
3. Заполнить BOT_TOKEN, ADMIN_TELEGRAM_IDS (JSON-массив числовых ID, например [123456789]) и POSTGRES_PASSWORD в .env.
4. `docker compose up -d --build`
5. `docker compose logs -f bot`
6. Открыть бота в Telegram и отправить /start.

Остановка: `docker compose down` (данные тома остаются). Не использовать down -v без намерения удалить данные.
Тесты: `python -m pip install -r requirements.txt`, затем `python -m pytest -q`.
Лицензия пока не выбрана. Не включайте реальные данные в публичный репозиторий.
Документация: docs/TECHNICAL_SPEC.md, docs/ARCHITECTURE.md, docs/ROADMAP.md.
