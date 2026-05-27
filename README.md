# 1С New User Onboarding & Sales Agent

Production-ready FastAPI-приложение для AI-агента B2B-продаж, клиентского онбординга и браузерной работы с входящей почтой новых пользователей 1С.

Агент помогает аккуратно выйти на контакт, не имитирует фирму "1С", не критикует текущих партнеров, не использует язык перехвата и всегда добавляет безопасный opt-out в первом касании.

## Возможности

- Полностью русскоязычный браузерный кабинет на `/`.
- Сохранение профиля вашей компании для генерации ответов.
- Подключение к `Gmail API`, `Microsoft Graph` и `Яндекс.Почте`.
- Для Яндекс.Почты поддержаны два режима: `OAuth через браузер` и `email ящика + пароль приложения IMAP`.
- Синхронизация писем, хранение локальной копии и просмотр карточек писем.
- Пакетная обработка входящего ящика: triage `registration / transition / manual_review / noise`.
- Автоматическое создание или привязка лидов из писем.
- Подготовка очереди исходящих черновиков без ручного клика по каждому письму.
- Отправка писем с отдельного sender mailbox по SMTP.
- Анализ письма: интент, срочность, тип лида, сигналы, missing data, lead score и suggested reply.
- Действия по письму: отметить прочитанным, архивировать, создать лида из письма.
- Создание лида и профиля 1С.
- Генерация первого сообщения `/generate-first-touch`.
- Генерация ответа на реакцию клиента `/generate-reply`.
- Risk analyzer с безопасной переписью сообщения `/analyze-risk`.
- Квалификация лида `/qualify-lead`.
- Lead scoring `/score-lead`.
- Планирование следующего шага `/plan-next-step`.
- SQLite по умолчанию, PostgreSQL через `DATABASE_URL`.
- Готовая упаковка для бесплатного cloud deploy: `Dockerfile` + `start.sh`.
- Локальный launcher для macOS: `.app` и `.command`-скрипты в `macos_app/`.
- OpenAI API опционально: по умолчанию используются безопасные deterministic templates.

## Быстрый старт

```bash
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
uvicorn app.main:app --reload
```

Открыть:

- Web UI: `http://127.0.0.1:8000/`
- OpenAPI: `http://127.0.0.1:8000/docs`
- Health: `http://127.0.0.1:8000/health`

При первом открытии `/` приложение не пустит в кабинет сразу: сначала нужно пройти первичную настройку администратора и TOTP на `/auth/setup`.

## Бесплатное облако: Koyeb + Neon

Я подготовил проект под практичную бесплатную связку:

- `Koyeb` для FastAPI-приложения;
- `Neon` для PostgreSQL.

Почему именно так:

- у Koyeb есть официальный сценарий деплоя FastAPI и бесплатный инстанс;
- Koyeb официально пишет, что блокирует только outbound `25`, а для SMTP рекомендует `587`, так что отдельный ящик отправки через `465/587` не ломается;
- Neon дает serverless Postgres с `Free plan`, что для этого приложения заметно надежнее, чем SQLite в ephemeral cloud-среде.

Ссылки на официальные материалы:

- Koyeb FastAPI: [https://www.koyeb.com/docs/deploy/fastapi](https://www.koyeb.com/docs/deploy/fastapi)
- Koyeb ports FAQ: [https://www.koyeb.com/docs/faqs/general](https://www.koyeb.com/docs/faqs/general)
- Neon docs: [https://neon.com/docs/introduction](https://neon.com/docs/introduction)

### Что уже лежит в проекте

- [Dockerfile](/Users/viktorpelyh/Documents/Codex/2026-04-22-files-mentioned-by-the-user-landing/Dockerfile)
- [start.sh](/Users/viktorpelyh/Documents/Codex/2026-04-22-files-mentioned-by-the-user-landing/start.sh)
- [.dockerignore](/Users/viktorpelyh/Documents/Codex/2026-04-22-files-mentioned-by-the-user-landing/.dockerignore)

### Как развернуть

1. Создать бесплатную БД в Neon и скопировать строку подключения.
2. Загрузить этот проект в GitHub-репозиторий.
3. В Koyeb создать `Web Service` из GitHub-репозитория.
4. Выбрать deploy по `Dockerfile`.
5. Добавить переменные окружения:

```env
APP_ENV=cloud
LOG_LEVEL=INFO
AUTH_SESSION_SECRET=<long-random-secret>
AUTH_SECURE_COOKIE=true
AUTH_ENABLE_HSTS=true
DATABASE_URL=<Neon connection string>
OPENAI_API_KEY=<optional>
OPENAI_MODEL=gpt-4.1-mini
USE_OPENAI_GENERATION=false
YANDEX_OAUTH_CLIENT_ID=<optional>
YANDEX_OAUTH_CLIENT_SECRET=<optional>
YANDEX_OAUTH_REDIRECT_URI=https://<your-koyeb-domain>/mail/oauth/yandex/callback
```

6. Порт в Koyeb оставить `8000`, health check направить на `/health`.
7. После первого деплоя открыть `https://<your-app>.koyeb.app/` и пройти `/auth/setup`.

### Важные замечания по бою

- В cloud-режиме приложение теперь само блокирует небезопасный старт без `AUTH_SESSION_SECRET`.
- В cloud-режиме приложение ожидает `AUTH_SECURE_COOKIE=true`.
- Если в облаке оставить SQLite, приложение запустится, но в логах даст предупреждение: для боевого режима лучше Neon/Postgres.
- Для Yandex OAuth нужно не забыть поменять `YANDEX_OAUTH_REDIRECT_URI` с локального адреса на публичный домен Koyeb.

## Рабочее приложение для macOS

Я добавил локальный launcher, который поднимает FastAPI и открывает кабинет автоматически.

Файлы:

- [macos_app/launch_1c_agent.py](/Users/viktorpelyh/Documents/Codex/2026-04-22-files-mentioned-by-the-user-landing/macos_app/launch_1c_agent.py)
- [macos_app/stop_1c_agent.py](/Users/viktorpelyh/Documents/Codex/2026-04-22-files-mentioned-by-the-user-landing/macos_app/stop_1c_agent.py)
- [macos_app/build_macos_apps.sh](/Users/viktorpelyh/Documents/Codex/2026-04-22-files-mentioned-by-the-user-landing/macos_app/build_macos_apps.sh)
- [macos_app/Launch 1C Sales Agent.command](</Users/viktorpelyh/Documents/Codex/2026-04-22-files-mentioned-by-the-user-landing/macos_app/Launch 1C Sales Agent.command>)
- [macos_app/Stop 1C Sales Agent.command](</Users/viktorpelyh/Documents/Codex/2026-04-22-files-mentioned-by-the-user-landing/macos_app/Stop 1C Sales Agent.command>)

После сборки рядом появляются:

- `macos_app/1C Sales Agent.app`
- `macos_app/1C Sales Agent Stop.app`

### Сборка launcher-приложения

```bash
chmod +x macos_app/build_macos_apps.sh
./macos_app/build_macos_apps.sh
```

### Запуск

Вариант 1:

- открыть `macos_app/1C Sales Agent.app`

Вариант 2:

```bash
./macos_app/Launch\ 1C\ Sales\ Agent.command
```

Что делает launcher:

- ищет `.venv/bin/python`;
- поднимает `uvicorn app.main:app` на свободном локальном порту, начиная с `8000`;
- открывает кабинет в браузере;
- хранит служебное состояние и лог в `.runtime/1C Sales Agent/` внутри проекта.

Остановка:

- открыть `macos_app/1C Sales Agent Stop.app`

или

```bash
./macos_app/Stop\ 1C\ Sales\ Agent.command
```

Если macOS ругнется на неподписанное приложение, это обычное поведение для локально собранного `.app`. В таком случае откройте bundle через `Right Click -> Open` один раз или используйте `.command`-скрипт.

## Браузерный кабинет

На главной странице доступен рабочий интерфейс:

- блок профиля компании;
- блок настройки отдельного ящика отправки;
- подключение почты по API;
- пакетная обработка входящего потока;
- список синхронизированных писем;
- карточка выбранного письма;
- аналитика агента и черновик ответа.
- очередь исходящих и результаты последней пакетной обработки.

Теперь кабинет, API и документация закрыты авторизацией:

- логин + пароль администратора;
- обязательный `TOTP` код из приложения-аутентификатора;
- серверная signed cookie session;
- rate limiting и временная блокировка после серии неудачных попыток;
- security headers для браузера;
- аудит входов и выходов в таблице `auth_audit_logs`.

## Безопасный вход и 2FA

### Что настраивается

Приложение добавляет отдельный контур доступа:

- первичный setup администратора;
- пароль хранится в виде `PBKDF2-SHA256` хеша;
- TOTP-секрет хранится в БД и используется для проверки 6-значного кода;
- все роуты, кроме `/health` и auth-страниц, закрыты авторизацией;
- `/docs`, `/redoc` и `/openapi.json` тоже больше не публичные.

### Переменные окружения

```env
AUTH_SESSION_SECRET=change-me-to-a-long-random-secret
AUTH_SESSION_COOKIE_NAME=one_c_agent_session
AUTH_SESSION_SAME_SITE=strict
AUTH_SESSION_TTL_HOURS=12
AUTH_SECURE_COOKIE=true
AUTH_ENABLE_HSTS=true
AUTH_CSRF_COOKIE_NAME=one_c_agent_csrf
AUTH_TOTP_ISSUER=1C Sales Agent
AUTH_RATE_LIMIT_ATTEMPTS=5
AUTH_RATE_LIMIT_WINDOW_SECONDS=900
AUTH_LOCKOUT_SECONDS=1800
```

Для локальной разработки можно оставить `AUTH_SECURE_COOKIE=false`, потому что приложение работает по `http://127.0.0.1`. На бою лучше включать `AUTH_SECURE_COOKIE=true` и ставить приложение за HTTPS reverse proxy.

Дополнительно уже включены:

- `SameSite=strict` для основной сессии;
- `CSRF` защита для всех изменяющих запросов;
- закрытый callback-flow не ломает Yandex OAuth, потому что public оставлен только callback с отдельной state-проверкой.

### Первый запуск

1. Открыть `http://127.0.0.1:8000/`
2. Попасть на `/auth/setup`
3. Скопировать `TOTP secret` или `otpauth URI`
4. Добавить его в Google Authenticator / Microsoft Authenticator / 1Password
5. Задать логин и пароль администратора
6. Ввести 6-значный код и завершить настройку

После этого приложение сразу создаст защищенную сессию и пустит в кабинет.

## Протокол доступа к серверу

Ниже тот baseline, который стоит считать обязательным для боевого сервера с этим приложением.

### 1. Доступ к серверу

- Только `SSH key-based auth`, без логина по паролю.
- `PermitRootLogin no`.
- Отдельные персональные админские учетные записи, не общий пользователь на всю команду.
- Доступ по SSH только через `VPN`, `bastion host` или `IP allowlist`.
- На внешнем периметре оставить только `443`, а `22` ограничить по IP.
- Включить `fail2ban` или аналог для SSH и reverse proxy.

### 2. Доступ к приложению

- Приложение публиковать только за `HTTPS`.
- `AUTH_SECURE_COOKIE=true`.
- `AUTH_ENABLE_HSTS=true`.
- Reverse proxy должен прокидывать корректный `X-Forwarded-For`.
- Swagger и OpenAPI оставлять доступными только после входа в систему.

### 3. Секреты и учетные данные

- Не хранить `.env` в git.
- `AUTH_SESSION_SECRET`, OAuth-секреты, SMTP-пароли и почтовые app passwords держать в переменных окружения или в менеджере секретов.
- Для Яндекса, Gmail, Microsoft 365 и SMTP использовать отдельные сервисные аккаунты, а не личные почты сотрудников.
- Регулярно ротировать пароли приложений и OAuth credentials.

### 4. Логи и аудит

- Хранить audit logs входов и выходов.
- Отдельно собирать access/error логи reverse proxy и приложения.
- Настроить оповещение на повторяющиеся неудачные логины.

### 5. Бэкапы и база

- Бэкапы БД делать регулярно и хранить отдельно от основного сервера.
- Доступ к БД ограничивать внутренней сетью или локальным сокетом.
- Для PostgreSQL использовать отдельного пользователя приложения с минимальными правами.

### 6. Операционный режим

- Обновления системы и Python-зависимостей ставить планово.
- Разделить входящий ящик, ящик отправки и административный доступ.
- Не использовать один и тот же пароль для входа в сервер, почту и приложение.

Текущий вариант поддерживает три провайдера:

- `gmail` -> Gmail REST API
- `microsoft` -> Microsoft 365 / Outlook через Graph API
- `yandex` -> IMAP Яндекс.Почты через OAuth или email ящика и пароль приложения

Токен или пароль приложения не сохраняется на сервере и используется только в текущем запросе на синхронизацию или действие.

### Яндекс OAuth

Если у вас есть OAuth-приложение Яндекса, можно включить браузерную авторизацию:

```env
YANDEX_OAUTH_CLIENT_ID=...
YANDEX_OAUTH_CLIENT_SECRET=...
YANDEX_OAUTH_REDIRECT_URI=http://127.0.0.1:8000/mail/oauth/yandex/callback
```

После этого в кабинете на `/` появляется кнопка `Войти через Яндекс`. Приложение:

- отправляет пользователя на Yandex OAuth;
- получает `authorization code`;
- меняет его на `access token`;
- подставляет токен обратно в форму;
- позволяет синхронизировать Яндекс.Почту уже без ручного ввода пароля приложения.

## Специализированный анализ писем 1С

Сервис умеет отдельно распознавать:

- автоматические письма о регистрации нового пользователя в `1С:Фреш`;
- письма о `прекращении обслуживания` и переходе к другой обслуживающей организации;
- обычные входящие письма клиентов с вопросами, ошибками, запросом стоимости или сопровождения.

Для таких писем агент строит не просто общий summary, а выделяет:

- `source_pattern`
- `lead_temperature`
- contact fields: имя, email, телефон, текущий партнер, код абонента в source comment
- более уместный `suggested_reply`: first-touch для автоматических уведомлений и reply для обычных писем

## Пакетная обработка

Пакетный режим нужен, чтобы агент сам разбирал ящик без ручного открытия каждого письма.

Что делает batch-run:

1. синхронизирует письма из выбранного ящика;
2. классифицирует их в `registration`, `transition`, `manual_review` или `noise`;
3. создает или привязывает лидов по email/телефону;
4. готовит исходящие черновики;
5. при включенном `auto_send` отправляет письма с отдельного sender mailbox.

`manual_review` оставлен намеренно: это полезный буфер для писем по 1С, которые не являются ни регистрацией, ни переходом, но выглядят рабочими.

## Отдельный ящик отправки

Чтобы письма уходили не с входящего ящика поддержки, а с другого адреса, используется отдельная сущность `OutboundMailbox`.

Сейчас поддержан SMTP-отправитель:

- `sender_email` и `sender_name` — что увидит клиент;
- `smtp_host`, `smtp_port`, `smtp_username`, `smtp_password` — как подключаться;
- `is_default` — ящик по умолчанию для batch-run и ручной досылки из очереди.

## OpenAI режим

По умолчанию `USE_OPENAI_GENERATION=false`, чтобы приложение работало без ключа и не зависело от внешнего API.

Чтобы включить LLM-генерацию:

```env
OPENAI_API_KEY=sk-...
OPENAI_MODEL=gpt-4.1-mini
USE_OPENAI_GENERATION=true
```

Даже при включенном OpenAI каждое сообщение проходит `ComplianceGuard` и `RiskAnalyzer`.

## PostgreSQL

```env
DATABASE_URL=postgresql+psycopg://user:password@localhost:5432/one_c_agent
```

## Тесты

```bash
pytest
```

## curl-примеры

После включения защиты все API-методы, кроме `/health`, требуют авторизованную сессию. Для браузера это обычная cookie-сессия после логина. Для `curl` удобно использовать cookie-jar.

### Health

```bash
curl http://127.0.0.1:8000/health
```

### Войти в API после настройки администратора

1. Получить CSRF token и cookie:

```bash
curl http://127.0.0.1:8000/auth/csrf -c cookies.txt
```

2. Выполнить логин с `X-CSRF-Token`:

```bash
curl -X POST http://127.0.0.1:8000/auth/login \
  -H 'Content-Type: application/json' \
  -H 'X-CSRF-Token: <csrf_token>' \
  -c cookies.txt \
  -b cookies.txt \
  -d '{
    "username": "admin",
    "password": "StrongPassword2026",
    "totp_code": "123456",
    "next_url": "/"
  }'
```

Дальше в защищенных `POST` запросах нужны оба параметра:

- `-b cookies.txt`
- `-H 'X-CSRF-Token: <csrf_token>'`

### Создать лида

```bash
curl -X POST http://127.0.0.1:8000/leads \
  -H 'Content-Type: application/json' \
  -H 'X-CSRF-Token: <csrf_token>' \
  -b cookies.txt \
  -d '{
    "lead": {
      "company_name": "ООО Ромашка",
      "inn": "7700000000",
      "contact_name": "Иван",
      "contact_position": "Бухгалтер",
      "email": "client@example.ru",
      "messenger": "Telegram",
      "city": "Москва",
      "source": "new_1c_registration",
      "registration_context": "новый зарегистрированный пользователь 1С",
      "detected_product": "1С:Фреш",
      "consent_status": "unknown",
      "lead_status": "new"
    },
    "profile": {
      "products": ["1С:Фреш"],
      "services": [],
      "works_in_fresh": true
    }
  }'
```

### Сохранить профиль компании

```bash
curl -X POST http://127.0.0.1:8000/company-profile \
  -H 'Content-Type: application/json' \
  -H 'X-CSRF-Token: <csrf_token>' \
  -b cookies.txt \
  -d '{
    "company_name": "Название компании",
    "legal_name": "ООО Название компании",
    "inn": "0000000000",
    "website": "https://example.ru",
    "manager_name": "Виктор",
    "manager_position": "Руководитель отдела продаж",
    "manager_phone": "+7 999 000-00-00",
    "manager_email": "mail@example.ru",
    "manager_messenger": "Telegram @vip1c_sales",
    "short_description": "сопровождение 1С, сервисы 1С, аудит, онбординг и консультации",
    "service_scope": ["1С:Фреш", "1С:КП", "1С-ЭДО", "обновления", "аудит баз"]
  }'
```

### Сгенерировать первое сообщение

```bash
curl -X POST http://127.0.0.1:8000/generate-first-touch \
  -H 'Content-Type: application/json' \
  -H 'X-CSRF-Token: <csrf_token>' \
  -b cookies.txt \
  -d '{
    "lead": {
      "company_name": "ООО Ромашка",
      "inn": "7700000000",
      "contact_name": "Иван",
      "contact_position": "Бухгалтер",
      "phone": "+7 999 111-22-33",
      "email": "client@example.ru",
      "messenger": "Telegram",
      "city": "Москва",
      "source": "new_1c_registration",
      "registration_context": "новый зарегистрированный пользователь 1С",
      "detected_product": "1С:Фреш",
      "detected_service": null,
      "current_partner_name": null,
      "consent_status": "unknown",
      "lead_status": "new"
    },
    "our_company": {
      "company_name": "Название компании",
      "legal_name": "ООО Название компании",
      "inn": "0000000000",
      "website": "https://example.ru",
      "manager_name": "Виктор",
      "manager_position": "Руководитель отдела продаж",
      "manager_phone": "+7 999 000-00-00",
      "manager_email": "mail@example.ru",
      "manager_messenger": "Telegram @vip1c_sales",
      "short_description": "сопровождение 1С, 1С:Фреш, сервисы 1С, консультации, аудит и подбор решений",
      "service_scope": [
        "1С:Фреш",
        "1С:ИТС/1С:КП",
        "1С-ЭДО",
        "1С-Отчетность",
        "1С:Подпись",
        "права пользователей",
        "обновления",
        "перенос данных",
        "аудит баз",
        "подбор решений 1С"
      ]
    },
    "channel": "messenger",
    "message_type": "first_touch",
    "tone": "calm_business",
    "goal": "помочь новому пользователю 1С и аккуратно закрепить прямую коммуникацию"
  }'
```

Ответ:

```json
{
  "subject": null,
  "body": "Здравствуйте, Иван. Меня зовут Виктор, руководитель отдела продаж в Название компании...",
  "call_to_action": "Уточните, пожалуйста, получилось ли войти в 1С:Фреш или есть вопрос.",
  "next_step": "Понять вопрос по 1С:Фреш и при необходимости собрать ИНН, логин и описание ошибки.",
  "missing_data": ["текущая задача", "формат базы", "текущее сопровождение или ИТС/1С:КП"],
  "risk_flags": [],
  "compliance_flags": ["include_opt_out", "needs_source_review"],
  "lead_score": 45,
  "scenario": "fresh_user_first_touch"
}
```

### Сгенерировать ответ клиенту

```bash
curl -X POST http://127.0.0.1:8000/generate-reply \
  -H 'Content-Type: application/json' \
  -d '{
    "lead": {
      "contact_name": "Иван",
      "messenger": "Telegram",
      "detected_product": "1С:Бухгалтерия",
      "consent_status": "unknown",
      "lead_status": "replied"
    },
    "our_company": {
      "company_name": "Название компании",
      "legal_name": "ООО Название компании",
      "inn": "0000000000",
      "website": "https://example.ru",
      "manager_name": "Виктор",
      "manager_position": "Руководитель отдела продаж",
      "manager_phone": "+7 999 000-00-00",
      "manager_email": "mail@example.ru",
      "manager_messenger": "Telegram @vip1c_sales",
      "short_description": "сопровождение 1С",
      "service_scope": ["1С:Фреш", "1С:ИТС/1С:КП"]
    },
    "client_message": "У нас уже есть партнер"
  }'
```

### Проверить риски

```bash
curl -X POST http://127.0.0.1:8000/analyze-risk \
  -H 'Content-Type: application/json' \
  -d '{
    "body": "Здравствуйте. Мы от 1С, ваш партнер не справится. Лучше переходите к нам.",
    "message_type": "first_touch",
    "require_opt_out": true
  }'
```

### Квалифицировать лида

```bash
curl -X POST http://127.0.0.1:8000/qualify-lead \
  -H 'Content-Type: application/json' \
  -d '{
    "lead": {
      "contact_name": "Иван",
      "messenger": "Telegram",
      "detected_product": null,
      "consent_status": "unknown",
      "lead_status": "new"
    },
    "latest_client_message": null
  }'
```

### Оценить коммерческий потенциал

```bash
curl -X POST http://127.0.0.1:8000/score-lead \
  -H 'Content-Type: application/json' \
  -d '{
    "lead": {
      "inn": "7700000000",
      "contact_name": "Иван",
      "messenger": "Telegram",
      "detected_product": "1С:Фреш",
      "source": "new_1c_registration",
      "consent_status": "unknown",
      "lead_status": "new"
    },
    "latest_client_message": "Не могу войти в 1С:Фреш, пишет ошибку"
  }'
```

### Запланировать следующий шаг

```bash
curl -X POST http://127.0.0.1:8000/plan-next-step \
  -H 'Content-Type: application/json' \
  -d '{
    "lead": {
      "inn": "7700000000",
      "contact_name": "Иван",
      "messenger": "Telegram",
      "detected_product": "1С:Фреш",
      "source": "new_1c_registration",
      "consent_status": "unknown",
      "lead_status": "replied"
    },
    "latest_client_message": "Не могу войти в 1С:Фреш, пишет ошибку"
  }'
```

### Проверить подключение к Gmail или Microsoft 365

```bash
curl -X POST http://127.0.0.1:8000/mail/connect/test \
  -H 'Content-Type: application/json' \
  -d '{
    "provider": "gmail",
    "access_token": "ya29.a0..."
  }'
```

### Проверить подключение к Яндекс.Почте

```bash
curl -X POST http://127.0.0.1:8000/mail/connect/test \
  -H 'Content-Type: application/json' \
  -d '{
    "provider": "yandex",
    "login": "box@yandex.ru",
    "password": "пароль_приложения"
  }'
```

### Сохранить отдельный ящик отправки

```bash
curl -X POST http://127.0.0.1:8000/mail/outbound-mailboxes \
  -H 'Content-Type: application/json' \
  -d '{
    "mailbox_name": "Sales Sender",
    "sender_email": "sales@example.ru",
    "sender_name": "Отдел сопровождения 1С",
    "smtp_host": "smtp.example.ru",
    "smtp_port": 465,
    "smtp_username": "sales@example.ru",
    "smtp_password": "secret",
    "use_ssl": true,
    "use_starttls": false,
    "is_default": true
  }'
```

Через OAuth token:

```bash
curl -X POST http://127.0.0.1:8000/mail/connect/test \
  -H 'Content-Type: application/json' \
  -d '{
    "provider": "yandex",
    "access_token": "y0_..."
  }'
```

### Синхронизировать письма

```bash
curl -X POST http://127.0.0.1:8000/mail/messages/sync \
  -H 'Content-Type: application/json' \
  -d '{
    "provider": "microsoft",
    "access_token": "eyJ0eXAiOiJKV1QiLCJ...",
    "limit": 15,
    "query": "1С Фреш",
    "unread_only": true
  }'
```

Пример для Яндекс.Почты:

```bash
curl -X POST http://127.0.0.1:8000/mail/messages/sync \
  -H 'Content-Type: application/json' \
  -d '{
    "provider": "yandex",
    "login": "box@yandex.ru",
    "password": "пароль_приложения",
    "limit": 20,
    "query": "1С:Фреш",
    "unread_only": true
  }'
```

Пример для Яндекс.Почты через OAuth:

```bash
curl -X POST http://127.0.0.1:8000/mail/messages/sync \
  -H 'Content-Type: application/json' \
  -d '{
    "provider": "yandex",
    "access_token": "y0_...",
    "limit": 20,
    "query": "1С:Фреш",
    "unread_only": true
  }'
```

### Запустить пакетную обработку ящика

```bash
curl -X POST http://127.0.0.1:8000/mail/batch-process \
  -H 'Content-Type: application/json' \
  -d '{
    "provider": "yandex",
    "login": "support1@1cfresh.info",
    "password": "пароль_приложения",
    "limit": 20,
    "query": "1С",
    "unread_only": false,
    "our_company_id": 1,
    "outbound_mailbox_id": 1,
    "create_leads": true,
    "auto_send": false,
    "force_reprocess": false
  }'
```

### Получить результаты пакетной обработки

```bash
curl http://127.0.0.1:8000/mail/processing-results
```

### Получить очередь исходящих

```bash
curl http://127.0.0.1:8000/mail/outbound-messages
```

### Отправить письмо из очереди с отдельного ящика

```bash
curl -X POST http://127.0.0.1:8000/mail/outbound-messages/1/send \
  -H 'Content-Type: application/json' \
  -d '{
    "outbound_mailbox_id": 1
  }'
```

### Получить список синхронизированных писем

```bash
curl http://127.0.0.1:8000/mail/messages
```

### Разобрать письмо агентом

```bash
curl -X POST http://127.0.0.1:8000/mail/messages/1/analyze \
  -H 'Content-Type: application/json' \
  -d '{
    "our_company_id": 1
  }'
```

### Выполнить действие по письму

```bash
curl -X POST http://127.0.0.1:8000/mail/messages/1/actions \
  -H 'Content-Type: application/json' \
  -d '{
    "provider": "gmail",
    "access_token": "ya29.a0...",
    "action": "mark_read"
  }'
```

Доступные действия:

- `mark_read`
- `archive`
- `create_lead`

## Compliance-правила

Первое касание всегда должно содержать:

- имя и должность менеджера;
- название нашей организации;
- понятную сервисную пользу;
- один диагностический вопрос;
- прямой контакт;
- возможность отказаться от дальнейших сообщений.

Если `consent_status=do_not_contact`, генерация продающего сообщения блокируется и возвращается сценарий `blocked`.
