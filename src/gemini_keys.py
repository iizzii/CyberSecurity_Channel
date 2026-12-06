"""Shared Gemini API key rotation helper (supports GEMINI_API_KEY, GEMINI_API_KEY1, GEMINI_API_KEY2)."""

from __future__ import annotations

import os


def get_gemini_api_keys(explicit_key: str | None = None) -> list[str]:
    """Return deduplicated non-empty Gemini API keys in priority order."""
    candidates = (
        explicit_key,
        os.environ.get("GEMINI_API_KEY"),
        os.environ.get("GEMINI_API_KEY1"),
        os.environ.get("GEMINI_API_KEY2"),
    )
    keys: list[str] = []
    for raw in candidates:
        val = (raw or "").strip()
        if val and val not in keys:
            keys.append(val)
    return keys


def is_quota_exhausted_error(exc_or_msg: Exception | str) -> bool:
    """Return True if an exception or message indicates 429 RESOURCE_EXHAUSTED."""
    msg = str(exc_or_msg).upper()
    return "429" in msg or "RESOURCE_EXHAUSTED" in msg


def redact_secrets(text: str, keys: list[str]) -> str:
    """Redact any API keys from diagnostic error strings."""
    out = text
    for k in keys:
        if k and len(k) >= 6:
            out = out.replace(k, "***REDACTED***")
    return out
