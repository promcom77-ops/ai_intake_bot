import asyncio
import html
import io
import uuid
from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.enums import ParseMode
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from config import load_settings
from extractor import extract_lead
from resilience import RateLimitedGate
from schemas import LeadIntake
from sheets_writer import save_lead
from transcriber import transcribe_audio


class EditStates(StatesGroup):
    waiting_note = State()


PENDING_LEADS: dict[str, LeadIntake] = {}
ALLOWED_TEXT_EXTS = {".txt", ".md", ".csv", ".json", ".log"}


def _is_allowed(user_id: int | None, allowed: set[int]) -> bool:
    return not allowed or (user_id is not None and user_id in allowed)


def _format_card(lead: LeadIntake, provider: str) -> str:
    e = html.escape
    return (
        f"<b>Lead Draft</b> <code>({e(provider)})</code>\n"
        f"• <b>Name:</b> {e(lead.full_name)}\n"
        f"• <b>Company:</b> {e(lead.company)}\n"
        f"• <b>Contact:</b> {e(lead.email_or_handle or '—')}\n"
        f"• <b>Urgency:</b> <code>{e(lead.urgency)}</code> | <b>Budget:</b> {e(lead.budget_estimate)}\n"
        f"• <b>Use case:</b> {e(lead.use_case)}\n"
        f"• <b>Next step:</b> {e(lead.next_action)}\n"
        f"• <b>Key:</b> <code>{e(lead.dedup_key())}</code>"
    )


def _confirm_kb(draft_id: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="Save to Sheets", callback_data=f"save:{draft_id}"),
                InlineKeyboardButton(text="Edit note", callback_data=f"edit:{draft_id}"),
                InlineKeyboardButton(text="Cancel", callback_data=f"cancel:{draft_id}"),
            ]
        ]
    )


async def main() -> None:
    settings = load_settings()
    proxy = settings.telegram_proxy or None
    gate = RateLimitedGate(
        max_concurrent=settings.max_concurrent_ai,
        min_interval_sec=settings.min_request_interval_sec,
    )

    session = AiohttpSession(proxy=proxy)
    bot = Bot(
        token=settings.bot_token,
        session=session,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher()

    @dp.message(CommandStart())
    async def cmd_start(message: Message) -> None:
        if not _is_allowed(message.from_user.id if message.from_user else None, settings.allowed_user_ids):
            return
        await message.answer(
            "Send a <b>text lead</b>, <b>voice note</b>, or <b>.txt/.md/.csv/.json</b> file. "
            "I will extract structured CRM JSON and ask for your confirmation before saving."
        )

    async def _process_raw_text(message: Message, raw_text: str) -> None:
        status_msg = await message.answer("Parsing intake...")
        try:
            lead, provider = await extract_lead(
                raw_text,
                gemini_api_key=settings.gemini_api_key,
                gemini_model=settings.gemini_model,
                groq_api_key=settings.groq_api_key,
                groq_model=settings.groq_model,
                gate=gate,
                proxy=proxy,
            )
        except Exception as exc:
            await status_msg.edit_text(f"Extraction failed: <code>{html.escape(str(exc)[:300])}</code>")
            return

        draft_id = uuid.uuid4().hex[:10]
        PENDING_LEADS[draft_id] = lead
        await status_msg.edit_text(_format_card(lead, provider), reply_markup=_confirm_kb(draft_id))

    @dp.message(F.voice | F.audio)
    async def handle_audio(message: Message) -> None:
        if not _is_allowed(message.from_user.id if message.from_user else None, settings.allowed_user_ids):
            return
        media = message.voice or message.audio
        assert media is not None
        buf = io.BytesIO()
        await bot.download(media, destination=buf)
        filename = getattr(media, "file_name", None) or "voice.ogg"
        try:
            transcript = await transcribe_audio(
                buf.getvalue(),
                filename,
                api_key=settings.groq_api_key,
                model=settings.groq_whisper_model,
                gate=gate,
                proxy=proxy,
            )
        except Exception as exc:
            await message.answer(f"Transcription error: <code>{html.escape(str(exc)[:300])}</code>")
            return
        if not transcript:
            await message.answer("Empty transcript.")
            return
        await _process_raw_text(message, transcript)

    @dp.message(F.document)
    async def handle_document(message: Message) -> None:
        if not _is_allowed(message.from_user.id if message.from_user else None, settings.allowed_user_ids):
            return
        doc = message.document
        assert doc is not None
        name = (doc.file_name or "file.txt").lower()
        if not any(name.endswith(ext) for ext in ALLOWED_TEXT_EXTS):
            await message.answer("Unsupported file type. Send .txt, .md, .csv, .json, or voice.")
            return
        buf = io.BytesIO()
        await bot.download(doc, destination=buf)
        raw_text = buf.getvalue().decode("utf-8", errors="replace")[:15000]
        await _process_raw_text(message, raw_text)

    @dp.message(EditStates.waiting_note, F.text)
    async def handle_edit_note(message: Message, state: FSMContext) -> None:
        data = await state.get_data()
        draft_id = data.get("draft_id", "")
        lead = PENDING_LEADS.get(draft_id)
        await state.clear()
        if not lead:
            await message.answer("Draft expired.")
            return
        lead.next_action = f"{lead.next_action} | Note: {message.text.strip()}"
        await message.answer(_format_card(lead, "edited"), reply_markup=_confirm_kb(draft_id))

    @dp.message(F.text)
    async def handle_text(message: Message) -> None:
        if not _is_allowed(message.from_user.id if message.from_user else None, settings.allowed_user_ids):
            return
        await _process_raw_text(message, message.text)

    @dp.callback_query(F.data.startswith("save:"))
    async def on_save(callback: CallbackQuery, state: FSMContext) -> None:
        await state.clear()
        draft_id = callback.data.split(":", 1)[1]
        lead = PENDING_LEADS.pop(draft_id, None)
        if not lead:
            await callback.answer("Draft not found", show_alert=True)
            return
        saved, dest = await save_lead(
            lead,
            sa_json=settings.google_sa_json,
            sheet_id=settings.google_sheet_id,
            worksheet_name=settings.google_worksheet_name,
            fallback_csv_path=settings.fallback_csv_path,
        )
        text = (
            f"Saved to <code>{dest}</code> (key <code>{lead.dedup_key()}</code>)."
            if saved
            else f"Skipped duplicate (<code>{dest}</code>)."
        )
        await callback.message.edit_text(text)
        await callback.answer("Done")

    @dp.callback_query(F.data.startswith("edit:"))
    async def on_edit(callback: CallbackQuery, state: FSMContext) -> None:
        draft_id = callback.data.split(":", 1)[1]
        if draft_id not in PENDING_LEADS:
            await callback.answer("Draft expired", show_alert=True)
            return
        await state.set_state(EditStates.waiting_note)
        await state.update_data(draft_id=draft_id)
        await callback.message.answer("Send a short note to append to <b>next_action</b>:")
        await callback.answer()

    @dp.callback_query(F.data.startswith("cancel:"))
    async def on_cancel(callback: CallbackQuery, state: FSMContext) -> None:
        await state.clear()
        draft_id = callback.data.split(":", 1)[1]
        PENDING_LEADS.pop(draft_id, None)
        await callback.message.edit_text("Draft discarded.")
        await callback.answer("Cancelled")

    try:
        await dp.start_polling(bot)
    finally:
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())