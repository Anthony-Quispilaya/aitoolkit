from __future__ import annotations

import os

from research_toolkit.core.interfaces import Env


class OsEnv(Env):
    def get(self, key: str) -> str | None:
        return os.getenv(key)
