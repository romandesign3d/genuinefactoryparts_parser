# Получение долгоживущего OAuth refresh-токена для Google Sheets (read + write)

Инструкция под UI Google Cloud Console 2026 года. В 2024 Google переименовал «OAuth consent screen» в **Google Auth Platform**, поэтому старые гайды ведут к несуществующим пунктам меню.

**Тип клиента — Desktop app**, так как используется loopback-флоу (`run_local_server`), а не веб-сервер с фиксированным redirect URI.

Скоуп для чтения и записи: `https://www.googleapis.com/auth/spreadsheets`

---

## 1. Проект

Открыть [console.cloud.google.com](https://console.cloud.google.com), вверху в селекторе проектов выбрать существующий или создать New project.

## 2. Включить Sheets API

Меню → **APIs & Services → Library**: [console.cloud.google.com/apis/library](https://console.cloud.google.com/apis/library)

Найти **Google Sheets API** → **Enable**.

Это первый обязательный шаг: раздел Google Auth Platform появляется в меню только после включения хотя бы одного OAuth-совместимого API.

## 3. Настроить Google Auth Platform

Меню → **APIs & Services → Google Auth Platform**: [console.cloud.google.com/auth/overview](https://console.cloud.google.com/auth/overview)

Если просит — нажать **Get Started**. Настройки разбиты на вкладки: Branding, Audience, Data Access, Clients.

В мастере:

- **App Information**: App name (любое) + User support email (своя почта из дропдауна).
- **Audience → User type**: выбрать **External**.
  - Внимание: выбор External / Internal делается один раз и потом не меняется — для смены нужен новый проект.
- **Contact Information**: email для уведомлений. Принять User Data Policy → Continue.

## 4. Добавить скоуп

Вкладка **Data Access** → **Add or remove scopes** → добавить:

```
https://www.googleapis.com/auth/spreadsheets
```

Это read + write. Скоуп sensitive, поэтому при первой авторизации будет предупреждение «приложение не проверено» — для личного использования проходится в один клик (см. шаг 8).

## 5. Создать OAuth-клиент и скачать JSON

Вкладка **Clients** → **Create client**: [console.cloud.google.com/auth/clients](https://console.cloud.google.com/auth/clients)

- **Application type: Desktop app** (именно это, не Web application).
- Name — любой ярлык.
- **Create**.

После создания появится диалог с Client ID и кнопкой скачать credentials как JSON. Скачать — это `client_secret.json`.

## 6. Опубликовать в Production (ключевой шаг для долгоживущего токена)

Вернуться на вкладку **Audience** → **Publish app** → Confirm. Статус сменится с Testing на In production.

Зачем критично: в статусе Testing refresh-токен протухает каждые 7 дней и требует переавторизации. В Production токен долгоживущий.

Верификацию проходить НЕ нужно — она требуется только для раздачи приложения другим людям. Для себя предупреждение «unverified app» просто игнорируется один раз при авторизации.

## 7. Локально: установить библиотеки

```bash
pip install google-auth-oauthlib google-api-python-client
```

## 8. Локально: разовая авторизация → получить refresh-токен

Положить рядом `client_secret.json` и запустить один раз на машине с браузером:

```python
from google_auth_oauthlib.flow import InstalledAppFlow

SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]
flow = InstalledAppFlow.from_client_secrets_file("client_secret.json", SCOPES)
creds = flow.run_local_server(port=0)
open("token.json", "w").write(creds.to_json())
```

Откроется браузер. Так как скоуп sensitive и приложение не верифицировано, появится экран «Google hasn't verified this app» → **Advanced → Go to {имя приложения} (unsafe)** → выбрать аккаунт → подтвердить доступ.

Локальный сервер поймает редирект, обменяет код на токены и выключится. В `token.json` будет `refresh_token` — это и есть долгоживущий ключ.

## 9. Постоянная работа (без сервера и браузера)

```python
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build

SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]
creds = Credentials.from_authorized_user_file("token.json", SCOPES)

if creds.expired and creds.refresh_token:
    creds.refresh(Request())
    open("token.json", "w").write(creds.to_json())

sheets = build("sheets", "v4", credentials=creds)
# дальше read/write, например sheets.spreadsheets().values().batchUpdate(...)
```

Access-токен живёт около часа и рефрешится автоматически. Refresh-токен переиспользуется бесконечно. Сервер нужен только на шаге 8 (разово, несколько секунд).

---

## Развёртывание на VPS без браузера

Шаг 8 на headless-сервере напрямую не сделать (нужен браузер и localhost-редирект; старый OOB copy-paste Google задепрекейтил). Решение: пройти авторизацию на ноутбуке, получить `token.json`, скопировать его на сервер. Дальше сервер работает на нём сам.

## Срок жизни refresh-токена в Production

Токен перестаёт работать только если: не использовался полгода, отозван, изменены скоупы, либо в некоторых случаях сменён пароль аккаунта. Для личного аккаунта со своим приложением в Production — фактически «навсегда».

## Короткий путь для Google Workspace

Если делать под корпоративным Workspace-аккаунтом (а не личным gmail), на шаге 3 в Audience выбрать **Internal** вместо External. Тогда нет ни предупреждения «unverified», ни публикации — внутренние приложения сразу дают долгоживущие токены для пользователей домена. Чище, если таблицы и так живут в корпоративном workspace.

---

## Полезные ссылки

- Google Cloud Console: https://console.cloud.google.com
- API Library: https://console.cloud.google.com/apis/library
- Google Auth Platform (overview): https://console.cloud.google.com/auth/overview
- OAuth Clients: https://console.cloud.google.com/auth/clients
- Документация: настройка OAuth consent screen — https://developers.google.com/workspace/guides/configure-oauth-consent
- Документация: Sheets API — https://developers.google.com/workspace/sheets/api
- Скоупы Sheets API — https://developers.google.com/workspace/sheets/api/scopes
