"""Shared helper for optional Groq OpenAI-compatible REST calls without extra SDKs.

Never logs or returns API keys in error messages.
"""

import json
import re
from typing import Any

import httpx

from agenttrust.app.config import Settings

GROQ_CHAT_COMPLETIONS_URL = "https://api.groq.com/openai/v1/chat/completions"


class ProviderError(RuntimeError):
    """Raised when the configured LLM provider fails or returns invalid JSON."""


def call_llm_json(prompt: str, settings: Settings, timeout_seconds: float = 30.0) -> dict[str, Any]:
    """Call Groq chat completions REST endpoint and parse a JSON object response."""
    api_key = settings.groq_api_key.strip()
    if not api_key:
        raise ProviderError(
            "GROQ_API_KEY is not configured. Set GROQ_API_KEY in .env or switch AGENTTRUST_MODE=mock."
        )
    payload = {
        "model": settings.groq_model,
        "messages": [{"role": "user", "content": prompt}],
        "response_format": {"type": "json_object"},
        "temperature": 0.2,
    }
    try:
        response = httpx.post(
            GROQ_CHAT_COMPLETIONS_URL,
            headers={"Authorization": f"Bearer {api_key}"},
            json=payload,
            timeout=timeout_seconds,
        )
    except httpx.HTTPError as exc:
        raise ProviderError(f"Groq request failed ({type(exc).__name__}). Try AGENTTRUST_MODE=mock.") from exc

    if response.status_code == 429:
        raise ProviderError("Groq rate limit/quota exceeded (HTTP 429). Switch to AGENTTRUST_MODE=mock.")
    if response.status_code >= 400:
        raise ProviderError(
            f"Groq returned HTTP {response.status_code}. Check GROQ_MODEL/GROQ_API_KEY or use mock mode."
        )

    try:
        data = response.json()
        text = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, ValueError, TypeError) as exc:
        raise ProviderError("Groq returned an unexpected response structure.") from exc

    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", (text or "").strip(), flags=re.IGNORECASE)
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise ProviderError("Groq returned invalid JSON.") from exc
    if not isinstance(parsed, dict):
        raise ProviderError("Groq JSON response must be an object.")
    return parsed
