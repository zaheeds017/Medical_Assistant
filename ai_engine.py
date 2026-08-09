"""
ai_engine.py - OPTIONAL LLM-powered conversational layer.

If an API key is present in the environment, the chat endpoint augments the
safe local engine output with a friendly, conversational reply from an LLM.
If no key is present, the app transparently falls back to the local engine,
so the app always works (and always stays safe).

The local safety engine ALWAYS runs first. Even when the LLM is enabled,
emergency red-flags still short-circuit the response before any AI text is
generated, and the LLM is told it must not diagnose.

Supported providers (pick with the AI_PROVIDER env var):
  - "openai" (default): uses OPENAI_API_KEY and OPENAI_MODEL
  - "gemini": uses GEMINI_API_KEY (or OPENAI_API_KEY) and GEMINI_MODEL,
    via Gemini's OpenAI-compatible endpoint.

Everything here is designed to fail gracefully: if the LLM call errors, the
caller falls back to the local engine result.
"""

import json
import os

# The OpenAI SDK is a hard dependency so imports are safe, but nothing is
# *called* unless a key is configured.
from openai import OpenAI

DEFAULT_SYSTEM_PROMPT = (
    "You are a cautious, educational health assistant. You NEVER diagnose, "
    "you never give a treatment decision, and you always remind people to see "
    "a real healthcare professional for serious or unclear concerns. "
    "Answer in plain, warm, everyday language. Keep answers short and kind. "
    "If the safety data below says EMERGENCY, your only job is to urge "
    "immediate emergency care - do not add self-care tips."
)


def is_enabled():
    """True when an LLM API key is configured."""
    return bool(os.environ.get("OPENAI_API_KEY") or os.environ.get("GEMINI_API_KEY"))


def _client():
    provider = os.environ.get("AI_PROVIDER", "openai").lower()
    if provider == "gemini":
        return OpenAI(
            api_key=os.environ.get("GEMINI_API_KEY") or os.environ.get("OPENAI_API_KEY"),
            base_url="https://generativelanguage.googleapis.com/v1beta/openai",
        )
    return OpenAI(api_key=os.environ.get("OPENAI_API_KEY"))


def _model():
    provider = os.environ.get("AI_PROVIDER", "openai").lower()
    if provider == "gemini":
        return os.environ.get("GEMINI_MODEL", "gemini-2.0-flash")
    return os.environ.get("OPENAI_MODEL", "gpt-4o-mini")


def build_context(result):
    """Turn the local engine result into a compact safety context block."""
    ctx = {"disclaimer": result.get("disclaimer"),
           "emergency": result.get("emergency"),
           "emergency_flags": result.get("emergency_flags"),
           "matched_topics": [c["name"] for c in result.get("conditions", [])]}
    return json.dumps(ctx, ensure_ascii=False)


def chat_reply(user_message, result, history=None, system_prompt=None):
    """Return an LLM reply string. Raises on any error (caller falls back)."""
    system = system_prompt or DEFAULT_SYSTEM_PROMPT
    messages = [{"role": "system", "content": system}]
    messages.append({
        "role": "system",
        "content": "Safety check output for this message (do not contradict it): "
                   + build_context(result),
    })
    for turn in (history or [])[-8:]:
        messages.append(turn)
    messages.append({"role": "user", "content": user_message})

    resp = _client().chat.completions.create(
        model=_model(),
        messages=messages,
        temperature=0.4,
        max_tokens=500,
    )
    return resp.choices[0].message.content.strip()
