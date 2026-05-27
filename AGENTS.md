# AGENTS.md

Этот проект сейчас в формате "статический лендинг + лёгкая серверная прослойка на Google Apps Script для приёма лидов".

## Стек

- HTML: один файл лендинга `landing_express_audit_combat_v2.html`
- CSS: inline внутри HTML (CSS variables + media queries)
- JS: vanilla JS внутри HTML (форма, UTM, генерация сообщения, webhook)
- Backend (опционально): Google Apps Script Web App
  - Endpoint принимает `application/x-www-form-urlencoded`
  - Пишет лид в Google Sheets
  - Дублирует лид в Telegram через Bot API

## Ключевые файлы

- `landing_express_audit_combat_v2.html` — весь UI/логика лендинга
- `google_apps_script/Code.gs` — Google Apps Script Web App обработчик лидов

## Запуск локально

Лендинг статический, сборки нет.

- Просто открыть файл в браузере:
  - `open landing_express_audit_combat_v2.html`
- Или поднять локальный сервер (чтобы всё было "как на хостинге"):
  - `python3 -m http.server 8080`
  - открыть `http://localhost:8080/landing_express_audit_combat_v2.html`

## Боевой приём лидов (Telegram + Google Sheets)

### 1) Google Apps Script

Файл: `google_apps_script/Code.gs`

Скрипт ожидает Script Properties:

- `SHEET_ID` (обязательно): ID таблицы Google Sheets из URL
- `SHEET_NAME` (опционально): имя листа, по умолчанию `Leads`
- `TELEGRAM_BOT_TOKEN` (опционально): токен бота от BotFather
- `TELEGRAM_CHAT_ID` (опционально): куда слать сообщения
  - если не задано, по умолчанию используется `-1003910512732`

Важно про секреты:

- Не коммитим токены/ключи (Telegram bot token, CRM webhooks и т.п.) в репозиторий.
- Храним секреты в Script Properties (Apps Script) или в переменных окружения (если появится отдельный backend).

Деплой:

1. В Google Sheets: Extensions -> Apps Script
2. Вставить `Code.gs`
3. Project Settings -> Script Properties: заполнить значения
4. Deploy -> New deployment -> Web app
   - Execute as: Me
   - Who has access: Anyone
5. Скопировать Web App URL вида `https://script.google.com/macros/s/.../exec`

### 2) Подключение на лендинге

Файл: `landing_express_audit_combat_v2.html`

- В секции `<script>` найти константу `LEAD_WEBHOOK_URL` и вставить Web App URL.

Поведение:

- Всегда сохраняем лид в `localStorage` как резерв.
- Если `LEAD_WEBHOOK_URL` задан и вебхук вернул `200`, статус покажет "отправлено".
- В любом случае остаётся ручной fallback: кнопка "Открыть Telegram @vip1c_sales" с предзаполненным текстом.

## Структура данных (Google Sheets)

Заголовки строк (порядок важен) задаются в `google_apps_script/Code.gs`:

- `receivedAt` — когда вебхук получил лид
- `createdAt` — когда пользователь нажал отправку формы
- `lead_id` — уникальный ID лида
- `full_name`, `last_name`, `first_name`, `patronymic`
- `phone`, `telegram`
- `company`, `scale`
- `processes`, `systems`, `task`
- `page_url`, `referrer`
- `language`, `timezone_offset_min`, `consent`
- `utm_source`, `utm_medium`, `utm_campaign`, `utm_content`, `utm_term`
- `status` — сейчас всегда `new`
- `user_agent`

## Правила кода

- Держим проект "один HTML-файл" без фреймворков и сборки.
- Не добавляем внешние зависимости без необходимости (лендинг должен работать даже как файл/на простом хостинге).
- Изменения в CSS предпочтительно через существующие CSS variables (`:root`), без случайных цветов/шрифтов.
- Любые изменения формы должны сохранять:
  - UTM захват
  - consent checkbox required
  - fallback в Telegram
- В JS избегаем тяжёлых библиотек; только нативные API.

## Самопроверка перед выкладкой

1. Открыть страницу на ширинах ~360px / ~768px / ~1280px, проверить читабельность и CTA.
2. Проверить якоря: `#lead`, `#packages`, `#process`, `#faq`.
3. Отправить тестовую заявку:
   - убедиться, что появился блок действий (Telegram/Copy)
   - проверить, что в `localStorage` появился объект в `express_audit_leads`
4. Если подключен `LEAD_WEBHOOK_URL`:
   - проверить новую строку в Google Sheets
   - проверить входящее сообщение в Telegram (в группу/чат)
5. Открыть DevTools Console: убедиться, что нет ошибок.
