from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build

SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]
creds = Credentials.from_authorized_user_file("token.json", SCOPES)

if creds.expired and creds.refresh_token:
    creds.refresh(Request())
    open("token.json", "w").write(creds.to_json())

sheets = build("sheets", "v4", credentials=creds)

SPREADSHEET_ID = "1Q27NaSMwr3EL5CbvMkLG6bbJ-MgWcAplPZYfywsxggU"

# 1. Читання даних з аркуша S1
read_resp = (
    sheets.spreadsheets()
    .values()
    .get(spreadsheetId=SPREADSHEET_ID, range="S1!A:B")
    .execute()
)
rows = read_resp.get("values", [])
print(f"Прочитано рядків з аркуша S1: {len(rows)}")
for i, row in enumerate(rows, start=1):
    print(f"{i}: {row}")

# 2. Запис у колонку C
write_resp = (
    sheets.spreadsheets()
    .values()
    .update(
        spreadsheetId=SPREADSHEET_ID,
        range="S1!C1",
        valueInputOption="USER_ENTERED",
        body={"values": [["test from API"]]},
    )
    .execute()
)
print(f"Записано комірок: {write_resp.get('updatedCells')} у {write_resp.get('updatedRange')}")
