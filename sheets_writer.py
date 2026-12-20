import asyncio
import csv
import os
from datetime import datetime, timezone
import gspread
from google.oauth2.service_account import Credentials
from schemas import LeadIntake

HEADERS = [
    "created_at_utc",
    "dedup_key",
    "full_name",
    "company",
    "email_or_handle",
    "urgency",
    "budget_estimate",
    "language",
    "use_case",
    "next_action",
]


def _append_csv_sync(csv_path: str, row: list[str]) -> tuple[bool, str]:
    exists = os.path.exists(csv_path)
    existing_keys: set[str] = set()
    if exists:
        with open(csv_path, "r", encoding="utf-8", newline="") as f:
            reader = csv.DictReader(f)
            for r in reader:
                if r.get("dedup_key"):
                    existing_keys.add(r["dedup_key"])

    if row[1] in existing_keys:
        return False, "duplicate_csv"

    with open(csv_path, "a", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        if not exists:
            writer.writerow(HEADERS)
        writer.writerow(row)
    return True, "csv"


def _append_gsheets_sync(
    sa_json: str,
    sheet_id: str,
    worksheet_name: str,
    row: list[str],
) -> tuple[bool, str]:
    scopes = [
        "https://www.googleapis.com/auth/spreadsheets",
        "https://www.googleapis.com/auth/drive",
    ]
    creds = Credentials.from_service_account_file(sa_json, scopes=scopes)
    client = gspread.authorize(creds)
    sh = client.open_by_key(sheet_id)
    try:
        ws = sh.worksheet(worksheet_name)
    except gspread.WorksheetNotFound:
        ws = sh.add_worksheet(title=worksheet_name, rows=1000, cols=len(HEADERS))

    existing = ws.get_all_values()
    if not existing:
        ws.append_row(HEADERS, value_input_option="USER_ENTERED")
    else:
        dedup_col = [r[1] for r in existing[1:] if len(r) > 1]
        if row[1] in dedup_col:
            return False, "duplicate_sheets"

    ws.append_row(row, value_input_option="USER_ENTERED")
    return True, "google_sheets"


async def save_lead(
    lead: LeadIntake,
    *,
    sa_json: str,
    sheet_id: str,
    worksheet_name: str,
    fallback_csv_path: str,
) -> tuple[bool, str]:
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
    row = [
        now_iso,
        lead.dedup_key(),
        lead.full_name,
        lead.company,
        lead.email_or_handle,
        lead.urgency,
        lead.budget_estimate,
        lead.language,
        lead.use_case,
        lead.next_action,
    ]

    if sheet_id and os.path.exists(sa_json):
        return await asyncio.to_thread(
            _append_gsheets_sync, sa_json, sheet_id, worksheet_name, row
        )
    return await asyncio.to_thread(_append_csv_sync, fallback_csv_path, row)