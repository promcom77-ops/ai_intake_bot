import os
from dataclasses import dataclass
from dotenv import load_dotenv

load_dotenv()


def _parse_allowed_users(raw: str) -> set[int]:
    ids: set[int] = set()
    for part in raw.split(","):
        part = part.strip()
        if part.isdigit():
            ids.add(int(part))
    return ids


@dataclass(frozen=True)
class Settings:
    bot_token: str
    telegram_proxy: str
    gemini_api_key: str
    gemini_model: str
    groq_api_key: str
    groq_model: str
    groq_whisper_model: str
    google_sa_json: str
    google_sheet_id: str
    google_worksheet_name: str
    fallback_csv_path: str
    max_concurrent_ai: int
    min_request_interval_sec: float
    allowed_user_ids: set[int]


def load_settings() -> Settings:
    bot_token = os.getenv("BOT_TOKEN", "").strip()
    if not bot_token:
        raise RuntimeError("BOT_TOKEN is required in .env")

    return Settings(
        bot_token=bot_token,
        telegram_proxy=os.getenv("TELEGRAM_PROXY", "").strip(),
        gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip(),
        groq_api_key=os.getenv("GROQ_API_KEY", "").strip(),
        groq_model=os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile").strip(),
        groq_whisper_model=os.getenv("GROQ_WHISPER_MODEL", "whisper-large-v3-turbo").strip(),
        google_sa_json=os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON", "service_account.json").strip(),
        google_sheet_id=os.getenv("GOOGLE_SHEET_ID", "").strip(),
        google_worksheet_name=os.getenv("GOOGLE_WORKSHEET_NAME", "Leads").strip(),
        fallback_csv_path=os.getenv("FALLBACK_CSV_PATH", "leads_fallback.csv").strip(),
        max_concurrent_ai=max(1, int(os.getenv("MAX_CONCURRENT_AI", "3"))),
        min_request_interval_sec=max(0.0, float(os.getenv("MIN_REQUEST_INTERVAL_SEC", "0.5"))),
        allowed_user_ids=_parse_allowed_users(os.getenv("ALLOWED_USER_IDS", "")),
    )