from __future__ import annotations

import hashlib


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8"), usedforsecurity=False).hexdigest()


def short_id(seed: str, *, length: int = 12) -> str:
    return sha256_hex(seed)[:length]
