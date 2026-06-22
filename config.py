"""Конфігурація парсера: Google Sheet, аркуш і параметри каталогу."""

import re

# --- Google Sheet ---
# Посилання на таблицю і назва аркуша (змінюються тут).
GSHEET_URL = ("https://docs.google.com/spreadsheets/d/"
              "1Q27NaSMwr3EL5CbvMkLG6bbJ-MgWcAplPZYfywsxggU/edit")
SHEET_NAME = "S1"

# OAuth (token.json лежить поряд з проєктом; створюється/оновлюється автоматично).
TOKEN_FILE = "token.json"
SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]

# --- Запис і стійкість ---
BATCH_SIZE = 5            # скільки рядків копити перед записом у таблицю (бережемо квоту)
API_RETRIES = 6            # спроб запису в Sheets при ліміті/недоступності (з backoff)
SCHEMA_RETRIES = 3         # спроб розпарсити одну схему до перезапуску сесії
MAX_RESTARTS = 5           # макс. перезапусків парсера «з відкриття сторінки»
SCHEMA_GIVEUP_RESTARTS = 2 # після стількох перезапусків через одну схему — пропустити її

# --- Що парсимо (шлях за ТЗ) ---
BRAND = "MTD Merged Data Staging"
BRAND_CATEGORY = "Troy-Bilt"
GROUP = "11-Push Walk-Behind Mowers"
YEARS = ["2025 Models", "2026 Models"]

# Заголовок таблиці (порядок колонок).
HEADER = ["full_path", "brand", "category", "group", "year",
          "model", "schema", "ref", "oem", "description", "price"]


def spreadsheet_id():
    """Витягує ID таблиці з посилання GSHEET_URL."""
    m = re.search(r"/d/([a-zA-Z0-9_-]+)", GSHEET_URL)
    return m.group(1) if m else GSHEET_URL


SPREADSHEET_ID = spreadsheet_id()
