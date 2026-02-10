from __future__ import annotations

from datetime import datetime

from research_toolkit.core.util.hashing import short_id


class DeterministicIdGenerator:
    def new_id(self, *, created_at: datetime, query: str) -> str:
        seed = f"{created_at.replace(microsecond=0).isoformat()}|{query.strip()}"
        return short_id(seed, length=12)
