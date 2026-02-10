from __future__ import annotations

import os
import re
from collections.abc import Iterable

_DEFAULT_SECRET_KEYS = [
    "OPENAI_API_KEY",
    "GEMINI_API_KEY",
    "ANTHROPIC_API_KEY",
    "SERPAPI_API_KEY",
    "TAVILY_API_KEY",
]


def _secret_values(keys: Iterable[str]) -> list[str]:
    values: list[str] = []
    for k in keys:
        v = os.getenv(k)
        if v:
            values.append(v)
    return values


def redact_text(text: str, *, extra_secrets: list[str] | None = None) -> str:
    if not text:
        return text

    secrets = _secret_values(_DEFAULT_SECRET_KEYS)
    if extra_secrets:
        secrets.extend([s for s in extra_secrets if s])

    redacted = text
    for secret in secrets:
        # Replace exact occurrences; avoid regex hazards
        redacted = redacted.replace(secret, "[REDACTED]")

    # Also redact common key-like patterns if they appear
    redacted = re.sub(r"\bsk-[A-Za-z0-9_-]{10,}\b", "[REDACTED]", redacted)
    return redacted


class RedactingFilter:
    def filter(self, record) -> bool:  # noqa: ANN001
        try:
            if isinstance(record.msg, str):
                record.msg = redact_text(record.msg)
            if record.args:
                record.args = tuple(
                    redact_text(a) if isinstance(a, str) else a for a in record.args
                )
        except Exception:
            # never break logging
            return True
        return True
