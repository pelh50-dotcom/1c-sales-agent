# DEPLOY (Google Apps Script)

Цель: после отправки формы лид автоматически попадает:

1) в Google Sheets  
2) в Telegram (супергруппа `-1003910512732`, если вы не переопределяли `TELEGRAM_CHAT_ID`)

## Шаги (1 раз)

1. Откройте таблицу Google Sheets и Apps Script:
   - Google Sheets -> Extensions -> Apps Script
2. Вставьте код из `google_apps_script/Code.gs` в `Code.gs` в Apps Script.
3. Зайдите в Apps Script: Project Settings -> Script Properties и задайте:
   - `TELEGRAM_BOT_TOKEN` = токен бота от BotFather (секрет)
   - `SHEET_ID` можно не задавать (в этом проекте уже есть дефолт), но лучше задать явно
   - `SHEET_NAME` = `Leads` (опционально)
   - `TELEGRAM_CHAT_ID` (опционально, дефолт уже есть)
4. Deploy -> New deployment -> Web app:
   - Execute as: Me
   - Who has access: Anyone
   - Deploy
5. Скопируйте Web App URL вида `https://script.google.com/macros/s/.../exec`

## Подключение на лендинге

В `landing_express_audit_combat_v2.html` найдите:

`const LEAD_WEBHOOK_URL = "";`

и вставьте Web App URL:

`const LEAD_WEBHOOK_URL = "https://script.google.com/macros/s/.../exec";`

## Быстрый тест

После деплоя отправьте тестовую заявку с лендинга.

Ожидаемое:
- в таблице появляется новая строка
- в Telegram-группе появляется сообщение

