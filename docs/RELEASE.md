# BirthdAI v1.0.0

Кандидат выпуска — проверенный commit PR Release Hardening, Alembic
`0012_release_hardening`. GitHub Actions проверяет Python, независимые
`audit_checks`, Mini App, контейнеры, модель PostgreSQL и сканирование образов.
Оператор фиксирует commit, платформу, идентификаторы образов, отчёты CI и
результаты [ручной приёмки](FINAL_ACCEPTANCE.md). R4 остаётся открытым до
проверки Telegram и эксплуатации на синтетическом стенде. Публикация тега
и переключение рабочей среды требуют решения владельца.

[Обновление существующего VPS и откат](RELEASE_UPGRADE.md) ·
[Копирование и восстановление](OPERATIONS.md) ·
[Мониторинг и шифрование копий](OPERATIONS_AUTOMATION.md).

## Сборка и обновление зависимостей

`requirements-runtime.txt` содержит только runtime-зависимости Python.
`requirements.txt` дополнительно включает pytest, HTTPX и тестовые зависимости.
Оба lock-файла фиксируют версии и допустимые SHA-256 дистрибутивов для Python 3.12.
Docker устанавливает только колёса из runtime lock. React использует
`npm ci` и `package-lock.json`. Образы Python, Node, Nginx и PostgreSQL
в конфигурации закреплены digest. Собирать на той же платформе, что и VPS.
Digest входов фиксирует версии, а не гарантирует одинаковый побитовый результат
произвольной пересборки. На выпуск передавать именно проверенные образы.

Обновление lock-файлов выполняется отдельным PR. Выбрать версии Python 3.12,
uv и npm, зафиксировать их в отчёте. Обновить ограничения в *.in, затем:

```bash
uv pip compile --python-version 3.12 --universal --generate-hashes \
  --no-header --no-annotate requirements-runtime.in -o requirements-runtime.txt
uv pip compile --python-version 3.12 --universal --generate-hashes \
  --no-header --no-annotate -c requirements-runtime.txt requirements-dev.in -o requirements.txt
python -m pip install --require-hashes --only-binary=:all: -r requirements.txt
python -m pip check
```

Сверить diff, обновить digest того же варианта ОС и архитектуры по Registry,
проверить миграции и повторить CI. Артефакт `release-image-audit` включает
локальные image IDs, platform, Registry digest там, где он есть, исходный отчёт
Trivy и CycloneDX для backend/web/PG16. CI сканирует сохранённые фактические
образы сборки, блокирует устранимые HIGH/CRITICAL. Остальные находки сохраняются
для оценки владельцем. Незакрытый отчёт, отсутствующий SBOM или недоступная база
сканера не считаются успешной проверкой. Не путать image ID и registry manifest
digest при экспорте образов.

## Контроль версии

- Проверить обновление существующей синтетической копии и чистый запуск.
- Сверить роли, аудит, локаль и журнал доставки после восстановления.
- Проверить реальный TLS и клиентов Telegram по протоколу R4.
- Подтвердить рабочий backup и согласовать окно, план остановки и отката.
- Зафиксировать решение владельца перед релизом и выпуском тега.

Первое сканирование выявило устранимые проблемы в старом Nginx 1.28.
Кандидат использует закреплённый Nginx 1.31.11 и запускает его от пользователя
nginx с временными путями в /tmp. Внешний Nginx на VPS проверяется отдельно.
[Бюллетени Nginx](https://nginx.org/en/security_advisories.html).

Повторный scan подтвердил исправление Nginx и выявил пакеты базовых ОС
и Go runtime в bundled gosu. Обновления Debian и BusyBox фиксируются в
Dockerfile и deploy/bookworm-security.sh. PostgreSQL сохраняет официальный
entrypoint и переключает UID на postgres через setpriv из исправленного util-linux.
Любой override образа PostgreSQL для сохранения локали нужно сканировать отдельно.
