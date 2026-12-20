import asyncio
import json
import httpx
from google import genai
from google.genai import types
from pydantic import ValidationError
from resilience import RateLimitedGate
from schemas import LeadIntake

SYSTEM_PROMPT = (
    "You are a B2B lead-intake parser. Extract structured CRM fields from raw "
    "messages, voice transcripts, or documents. Never invent emails or budgets; "
    "if missing, use empty string or 'Not specified'. Keep use_case and next_action concise."
)


async def _extract_with_gemini(
    raw_text: str,
    api_key: str,
    model: str,
    proxy: str | None = None,
) -> LeadIntake:
    http_options = types.HttpOptions(client_args={"proxy": proxy}) if proxy else None
    client = genai.Client(api_key=api_key, http_options=http_options)

    def _sync_call() -> str:
        response = client.models.generate_content(
            model=model,
            contents=f"{SYSTEM_PROMPT}\n\nRAW INTAKE:\n{raw_text}",
            config=types.GenerateContentConfig(
                temperature=0.1,
                response_mime_type="application/json",
                response_schema=LeadIntake,
            ),
        )
        return response.text or ""

    raw_json = await asyncio.to_thread(_sync_call)
    return LeadIntake.model_validate_json(raw_json)


async def _extract_with_groq(
    raw_text: str,
    api_key: str,
    model: str,
    proxy: str | None = None,
) -> LeadIntake:
    schema_hint = json.dumps(LeadIntake.model_json_schema(), ensure_ascii=False)
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    body = {
        "model": model,
        "temperature": 0.1,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": f"{SYSTEM_PROMPT}\nReturn JSON matching schema:\n{schema_hint}"},
            {"role": "user", "content": raw_text},
        ],
    }
    async with httpx.AsyncClient(timeout=45.0, proxy=proxy or None) as client:
        resp = await client.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers=headers,
            json=body,
        )
        resp.raise_for_status()
        content = resp.json()["choices"][0]["message"]["content"]
        return LeadIntake.model_validate_json(content)


async def extract_lead(
    raw_text: str,
    *,
    gemini_api_key: str,
    gemini_model: str,
    groq_api_key: str,
    groq_model: str,
    gate: RateLimitedGate,
    proxy: str | None = None,
) -> tuple[LeadIntake, str]:
    errors: list[str] = []

    if gemini_api_key:
        try:
            lead = await gate.run_with_retry(
                lambda: _extract_with_gemini(raw_text, gemini_api_key, gemini_model, proxy=proxy)
            )
            return lead, f"gemini:{gemini_model}"
        except (Exception, ValidationError) as exc:
            errors.append(f"Gemini: {exc}")

    if groq_api_key:
        try:
            lead = await gate.run_with_retry(
                lambda: _extract_with_groq(raw_text, groq_api_key, groq_model, proxy=proxy)
            )
            return lead, f"groq:{groq_model}"
        except (Exception, ValidationError) as exc:
            errors.append(f"Groq: {exc}")

    raise RuntimeError("All LLM providers failed -> " + " | ".join(errors))