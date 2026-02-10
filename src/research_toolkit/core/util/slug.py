from __future__ import annotations

import re

_non_alnum = re.compile(r"[^a-z0-9]+")


def slugify_topic(text: str) -> str:
    text = (text or "topic").strip().lower()
    text = _non_alnum.sub("-", text).strip("-")
    return text[:60] or "topic"
