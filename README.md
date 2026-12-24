<div align="center">

# BirthdAI

**A lightweight birthday and team-event assistant inside Telegram.**

Telegram bot · Mini App · Role-based access · Self-hosted

[![CI](https://github.com/diabolic0491/birthday-bot/actions/workflows/ci.yml/badge.svg?branch=develop)](https://github.com/diabolic0491/birthday-bot/actions/workflows/ci.yml?query=branch%3Adevelop)
[![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![TypeScript](https://img.shields.io/badge/TypeScript-React-3178C6?logo=typescript&logoColor=white)](https://www.typescriptlang.org/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)](https://www.postgresql.org/)

[Features](#features) · [Architecture](#architecture) · [Quick start](#quick-start) · [Documentation](#documentation) · [По-русски](#по-русски)

</div>

BirthdAI helps small teams remember colleagues' birthdays, coordinate celebrations and keep internal announcements in one place. Employees can maintain their own profile and gift wishlist; managers and administrators have separate tools for planning and administration. The same application supports a Telegram chat interface and a mobile-friendly Mini App with light and dark themes.

The current implementation is designed for **one organization per deployment**. The user interface is in Russian. This repository is a technical project showcase, not a publicly accessible instance or a multi-tenant SaaS.

## Mini App in action

Real application screenshots from automated tests in an isolated synthetic environment. All names, dates and the organization label are fixtures.

| Birthday directory / Дни рождения | Personal wishlist / Пожелания | Staff employee card / Карточка сотрудника |
| :---: | :---: | :---: |
| <img src="docs/images/showcase/birthday-directory.png" width="230" alt="Birthday directory in dark theme, showing synthetic employees and day/month dates"> | <img src="docs/images/showcase/employee-wishes.png" width="230" alt="Employee wishlist in light theme, with a synthetic gift wish"> | <img src="docs/images/showcase/employee-card.png" width="230" alt="Staff employee card in light theme, with synthetic profile and wishlist"> |

Снимки сделаны в настоящем интерфейсе Mini App на тестовых данных; рабочие записи не использованы.

## Features

| Everyday use | Team administration |
| --- | --- |
| Annual birthday directory and upcoming dates | Employee profiles, search, archive and restore |
| Personal profile and optional gift wishlist | Events, calendar and configurable staff reminders |
| Telegram chat interface and responsive Mini App | Excel import with preview and controlled exports |
| Light and dark themes | Invite-based access, delivery history and audit journal |
| Private, read-only birthday list for employees | Administrator-only announcements: selected recipients, preview and explicit confirmation |

### Role-based access

- **Employee:** self-service profile and wishes; read-only names and birthday day/month of active colleagues after onboarding.
- **Manager:** employee records, wishlists, calendar, events and Excel import.
- **Administrator:** account and access management, exports, organization settings, audit journal and manual announcements.

Automatic reminders are limited to explicitly assigned active managers/administrators in private chats. Manual announcements use a separate confirmed delivery flow and include only eligible private accounts. Group messaging and active financial collections are disabled.

## Architecture

```mermaid
flowchart LR
    T["Telegram"] --> B["Bot · aiogram"]
    T --> W["Mini App · React / TypeScript"]
    W --> A["FastAPI"]
    B --> S["Shared application services"]
    A --> S
    S --> D[("PostgreSQL")]
    M["Alembic migrations"] --> D
    B --> Q["Scheduler / delivery worker"]
    Q --> S
```

| Layer | Technology |
| --- | --- |
| Bot | Python 3.12, aiogram 3, long polling, APScheduler |
| Mini App | React, TypeScript, Vite, Tailwind CSS, TanStack Query |
| API / data | FastAPI, SQLAlchemy async, asyncpg, PostgreSQL 16, Alembic |
| Operations | Docker Compose, Nginx, database backup/restore utilities |
| Quality | pytest, PostgreSQL integration tests, Vitest, Playwright, axe, GitHub Actions |

The API and bot share business rules and storage, rather than duplicating authorization logic. The polling process owns scheduling/delivery; the API does not run a second scheduler. Schema changes are applied by the migration service before application startup.

### Security and privacy by design

- Telegram authorization is verified on the server; access checks are role- and resource-specific.
- Employee birthday directory responses expose only names and day/month, not full records.
- Invitations expire and are single-use; privileged actions require confirmation.
- Imports are validated before applying changes; manual messages are previewed against a fixed selection of eligible recipients.
- Secrets belong in local environment configuration, not Git. Use separate synthetic data and a dedicated test bot for testing.
- Delivery status is recorded; exactly-once Telegram delivery is not guaranteed.

These are implemented design controls, not a claim of independent certification. Automated tests use isolated PostgreSQL databases and synthetic Telegram data. Real-device checks and deployment configuration require separate acceptance.

## Quick start

> Use an isolated development environment. Never reuse a production bot token, database or employee data.

### Try the interface components locally, without Telegram

With Node.js 22.22.1 and npm 10.9.4:

```bash
git clone --branch develop https://github.com/diabolic0491/birthday-bot.git
cd birthday-bot/frontend
npm ci
npm run dev
```

Open [http://127.0.0.1:5173/preview.html](http://127.0.0.1:5173/preview.html) for the development-only component preview. It contains synthetic UI examples and does not connect to a real account. The production bundle does not contain this preview.

### Run a test bot with Docker Compose

Requirements: Docker with Compose v2, a separate test Telegram bot, and a private local configuration file.

```bash
git clone --branch develop https://github.com/diabolic0491/birthday-bot.git
cd birthday-bot
cp .env.example .env
```

Windows PowerShell: use `Copy-Item .env.example .env` instead.

Set the following locally in `.env` before starting:

- `BOT_TOKEN`: token from BotFather for the **test** bot only.
- `ADMIN_TELEGRAM_IDS`: JSON array containing the test administrator's numeric Telegram ID.
- `POSTGRES_PASSWORD`: a fresh password for this local database.
- `POSTGRES_DB`: a unique test database name.
- `MINIAPP_DISPLAY_NAME`: synthetic value, e.g. `Example Team`.

```bash
docker compose -p birthdai-dev config --quiet
docker compose -p birthdai-dev up -d --build bot
docker compose -p birthdai-dev logs -f bot
```

Open the test bot privately in Telegram and send `/start`. The Mini App requires an authorized HTTPS test setup; follow the [Mini App runbook](docs/MINI_APP_RUN.md) instead of exposing the development server.

### Run checks

```bash
python -m pip install -r requirements.txt
python -m compileall -q app scripts
python -m pytest -q

cd frontend
npm ci
npm run typecheck
npm run lint
npm run test
npm run build
```

The Python integration suite requires a separate PostgreSQL 16 test database through `TEST_DATABASE_URL`; without it, integration tests are skipped. The [Mini App runbook](docs/MINI_APP_RUN.md) includes the Playwright workflow and test environment. The full pipeline runs Python integration tests with PostgreSQL, frontend tests, browser tests, bundle validation, and migration/container checks. See [CI runs](https://github.com/diabolic0491/birthday-bot/actions/workflows/ci.yml?query=branch%3Adevelop) for the current results.

## Documentation

| Guide | Purpose |
| --- | --- |
| [User guide (RU)](docs/USER_GUIDE.md) | Telegram menus, roles, wishes, reminders, Excel and announcements |
| [Current UX specification (RU)](docs/UX_V2_SPEC.md) | Functional scope and access policy |
| [Mini App runbook (RU)](docs/MINI_APP_RUN.md) | Local development, isolated tests and HTTPS setup |
| [Architecture notes (RU)](docs/ARCHITECTURE.md) | Technical decisions and implementation history |
| [Operations (RU)](docs/OPERATIONS.md) | Backups, restoration and safe deployment |
| [Final acceptance (RU)](docs/FINAL_ACCEPTANCE.md) | Manual acceptance checklist |
| [Roadmap (RU)](docs/ROADMAP.md) | Historical milestones and remaining acceptance work |

The current source is on `develop`. Historical specifications describe earlier iterations; the current UX policy and implemented behavior take precedence. No open-source license has been selected; public visibility does not grant a license to reuse or redistribute the code.

## По-русски

**BirthdAI** — корпоративный Telegram-бот и Mini App для дней рождения, пожеланий, календаря и внутренних объявлений. Сотрудники видят общий список дней рождения, редактируют собственный профиль и список пожеланий. Руководители работают с карточками, событиями и напоминаниями, администратор управляет доступом, экспортом, журналом и ручной рассылкой.

Приложение рассчитано на одну организацию и самостоятельное развёртывание. Интерфейс русскоязычный, поддерживает светлую и тёмную темы. В репозитории приведены инструкции для отдельной тестовой среды, а не для подключения к действующей организации.

[Руководство пользователя](docs/USER_GUIDE.md) · [Локальный запуск Mini App](docs/MINI_APP_RUN.md) · [Эксплуатация](docs/OPERATIONS.md)
