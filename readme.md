# AI Lead Intake Bot (`ai_intake_bot`)

Референсный Telegram-бот на Python (`aiogram` 3) для приёма, нормализации, подтверждения и дедупликации входящих лидов. Проект спроектирован как переиспользуемый каркас: под конкретную задачу клиента заменяются адаптеры LLM, транскрибации и хранения (CSV, SQLite, Google Sheets, CRM).

## Архитектура и поток данных

```text
Telegram (text / voice)
  │
  ├─► Voice: transcriber.py (Groq Whisper -> Gemini fallback via TELEGRAM_PROXY)
  │
  ▼
Normalization & Extraction (Gemini primary, Groq secondary)
  │
  ▼
FSM Approval Card (Save / Edit note / Cancel)
  │
  ▼
Deduplication (dedup_key) -> Local Storage (leads_fallback.csv)
```

- **Транспорт и прокси:** внешние запросы маршрутизируются через `TELEGRAM_PROXY` (включая `httpx` и `google-genai` при наличии поддержки прокси).
- **Оркестрация текста:** основной контур ориентирован на Gemini (`gemini-3.5-flash-lite`) с возможностью резервного провайдера (например, Groq `openai/gpt-oss-120b`).
- **Транскрибация голоса (`transcriber.py`):** двухпровайдерный адаптер — сначала пробует Groq Whisper (`whisper-large-v3` / `whisper-large-v3-turbo`), при ошибке или ограничении доступа выполняет откат на Gemini.
- **Хранение и дедупликация:** локальный `leads_fallback.csv` с вычислением `dedup_key`, чтобы повторные отправки одного и того же лида не засоряли таблицу.

## Известные ограничения провайдеров (практический опыт)

- **Groq Whisper (`403` / `model_permission_blocked_org`):** в ряде организаций/аккаунтов модели Whisper могут быть заблокированы на уровне настроек организации. В этом случае `transcriber.py` фиксирует предупреждение и переходит к резервному пути.
- **Формат ключей Gemini:** стандартный `generativelanguage.googleapis.com` ожидает ключи Google AI Studio; ключи иного контура/режима (например, с префиксом `AQ...`) могут отклоняться с `400 INVALID_ARGUMENT`.
- **Выгрузка:** Google Sheets оставлен как опциональное расширение (отложенный технический долг); базовый сценарий работает на `leads_fallback.csv`.

## Быстрый старт

1. Создайте виртуальное окружение и установите зависимости:
   ```powershell
   python -m venv .venv
   .venv\Scripts\Activate.ps1
   pip install -U aiogram httpx google-genai python-dotenv
   ```
2. Подготовьте `.env` (не коммитить в репозиторий):
   ```env
   BOT_TOKEN=your_telegram_bot_token
   TELEGRAM_PROXY=http://user:pass@host:port
   GEMINI_API_KEY=your_gemini_api_key
   GEMINI_MODEL=gemini-3.5-flash-lite
   GROQ_API_KEY=your_groq_api_key
   GROQ_WHISPER_MODEL=whisper-large-v3
   LEADS_CSV_PATH=leads_fallback.csv
   ```
3. Запустите бота (убедившись, что не запущены фоновые экземпляры с polling):
   ```powershell
   python bot.py
   ```

## Структура проекта (референс)

- `bot.py` — хэндлеры `aiogram` 3, FSM-подтверждение карточек `Lead Draft`, защита от конфликтов polling.
- `config.py` — загрузка и валидация настроек из окружения.
- `transcriber.py` — двухпровайдерная транскрибация голоса (Groq Whisper + Gemini fallback).
- `extractor.py` — извлечение структурированных полей лида.
- `storage.py` / CSV-слой — `dedup_key` и запись в `leads_fallback.csv`.
- `README.md` — документация проекта.
- `.gitignore` — правила исключения секретов, кэша и локальных данных.