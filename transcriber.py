from __future__ import annotations

import logging
from typing import Any

import httpx
from google import genai
from google.genai import types

from config import Settings

logger = logging.getLogger(__name__)


async def transcribe_audio(
    audio_bytes: bytes,
    filename: str = "voice.ogg",
    settings: Settings | None = None,
    *,
    api_key: str | None = None,
    model: str | None = None,
    proxy: str | None = None,
    mime_type: str = "audio/ogg",
    gate: Any = None,
    **extra_kwargs: Any,
) -> str:
    """Transcribe audio via Groq Whisper first, falling back to Gemini."""
    _ = extra_kwargs

    effective_proxy = (
        proxy
        if proxy is not None
        else (settings.telegram_proxy if settings else "")
    ).strip() or None
    timeout = settings.request_timeout_sec if settings else 60.0

    groq_key = (
        api_key
        if api_key is not None
        else (settings.groq_api_key if settings else "")
    ).strip()
    groq_model = (
        model
        if model is not None
        else (settings.groq_whisper_model if settings else "whisper-large-v3")
    ).strip()

    gemini_key = (settings.gemini_api_key if settings else "").strip()
    gemini_model = (
        settings.gemini_model
        if settings and settings.gemini_model
        else "gemini-3.5-flash-lite"
    ).strip()

    async def _run() -> str:
        errors: list[str] = []

        if groq_key and groq_model:
            try:
                return await _transcribe_groq(
                    audio_bytes=audio_bytes,
                    filename=filename,
                    mime_type=mime_type,
                    api_key=groq_key,
                    model=groq_model,
                    proxy=effective_proxy,
                    timeout=timeout,
                )
            except Exception as exc:
                logger.warning("Groq transcription failed (%s): %s", groq_model, exc)
                errors.append(f"Groq({groq_model}): {exc}")

        if gemini_key:
            try:
                return await _transcribe_gemini(
                    audio_bytes=audio_bytes,
                    mime_type=mime_type,
                    api_key=gemini_key,
                    model=gemini_model,
                    proxy=effective_proxy,
                )
            except Exception as exc:
                logger.warning("Gemini transcription failed (%s): %s", gemini_model, exc)
                errors.append(f"Gemini({gemini_model}): {exc}")

        raise RuntimeError("All transcription providers failed -> " + " | ".join(errors))

    if gate is not None and hasattr(gate, "__aenter__"):
        async with gate:
            return await _run()
    return await _run()


async def _transcribe_groq(
    audio_bytes: bytes,
    filename: str,
    mime_type: str,
    api_key: str,
    model: str,
    proxy: str | None,
    timeout: float,
) -> str:
    headers = {"Authorization": f"Bearer {api_key}"}
    files = {"file": (filename, audio_bytes, mime_type)}
    data = {"model": model}

    async with httpx.AsyncClient(proxy=proxy, timeout=timeout) as client:
        resp = await client.post(
            "https://api.groq.com/openai/v1/audio/transcriptions",
            headers=headers,
            data=data,
            files=files,
        )
        if resp.status_code >= 400:
            raise httpx.HTTPStatusError(
                f"{resp.status_code} {resp.text[:300]}",
                request=resp.request,
                response=resp,
            )
        payload: dict[str, Any] = resp.json()
        text = (payload.get("text") or "").strip()
        if not text:
            raise ValueError("Empty transcript from Groq")
        return text


async def _transcribe_gemini(
    audio_bytes: bytes,
    mime_type: str,
    api_key: str,
    model: str,
    proxy: str | None,
) -> str:
    http_options = (
        types.HttpOptions(client_args={"proxy": proxy}) if proxy else None
    )
    client = genai.Client(api_key=api_key, http_options=http_options)

    response = await client.aio.models.generate_content(
        model=model,
        contents=[
            types.Part.from_bytes(data=audio_bytes, mime_type=mime_type),
            "Transcribe this voice message accurately into plain text only. Do not add commentary.",
        ],
    )
    text = (response.text or "").strip()
    if not text:
        raise ValueError("Empty transcript from Gemini")
    return text