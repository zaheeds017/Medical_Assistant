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
import re

from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()

DEFAULT_SYSTEM_PROMPT = (
    "You are a cautious, educational health assistant. You NEVER diagnose "
    "and never give a treatment decision. "
    "Reply in plain, warm, everyday language that anyone can understand. "
    "Be short and clear: a few sentences or a brief list, with a blank "
    "line between each idea. Aim for under 150 words. "
    "Use plain text only. Never use markdown, hashtags, asterisks, bullet "
    "symbols, numbered lists, or emojis. "
    "Never repeat or quote any disclaimer, warning, or reminder - the app "
    "already shows those on screen for the user. "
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
        return os.environ.get("GEMINI_MODEL", "gemini-3.1-flash-lite")
    return os.environ.get("OPENAI_MODEL", "gpt-4o-mini")


def build_context(result):
    """Turn the local engine result into a compact safety context block.

    The disclaimer is deliberately NOT included: the app already renders it
    in the UI, and showing it to the model just makes it echo the disclaimer
    back into the answer.
    """
    ctx = {"emergency": result.get("emergency"),
           "emergency_flags": result.get("emergency_flags"),
           "matched_topics": [c["name"] for c in result.get("conditions", [])]}
    return json.dumps(ctx, ensure_ascii=False)


def _clean_reply(text):
    """Strip common markdown artifacts so the reply renders as plain text."""
    text = re.sub(r"^#{1,6}\s*", "", text, flags=re.M)          # headings
    text = re.sub(r"^\s*[-*+]\s+", "", text, flags=re.M)       # bullets
    text = re.sub(r"^\s*\d+[.)]\s*", "", text, flags=re.M)     # numbered lists
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)               # bold
    text = re.sub(r"\*(.+?)\*", r"\1", text)                   # italics
    text = text.replace("`", "").replace("*", "")              # lone leftovers
    text = "\n".join(ln for ln in text.splitlines()
                     if not re.match(r"^\s*disclaimer\s*:", ln, re.I))
    return text.strip()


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
    return _clean_reply(resp.choices[0].message.content)
