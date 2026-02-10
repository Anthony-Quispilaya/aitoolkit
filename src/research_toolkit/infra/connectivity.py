from __future__ import annotations

import requests

from research_toolkit.core.interfaces import ConnectivityChecker


class HttpConnectivityChecker(ConnectivityChecker):
    def __init__(self, *, url: str = "https://example.com", timeout_s: float = 3.0) -> None:
        self._url = url
        self._timeout_s = timeout_s

    def check(self) -> tuple[bool, str]:
        try:
            resp = requests.get(self._url, timeout=self._timeout_s)
            if 200 <= resp.status_code < 500:
                return True, f"OK ({self._url} -> {resp.status_code})"
            return False, f"Unexpected status ({self._url} -> {resp.status_code})"
        except Exception as e:  # noqa: BLE001
            return False, f"Unable to reach {self._url}: {e}"
