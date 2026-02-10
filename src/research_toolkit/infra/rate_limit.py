from __future__ import annotations

import threading
import time


class MinIntervalRateLimiter:
    def __init__(self, *, min_interval_s: float) -> None:
        self._min_interval_s = max(0.0, float(min_interval_s))
        self._lock = threading.Lock()
        self._last_call = 0.0

    def wait(self) -> None:
        if self._min_interval_s <= 0:
            return
        with self._lock:
            now = time.monotonic()
            elapsed = now - self._last_call
            remaining = self._min_interval_s - elapsed
            if remaining > 0:
                time.sleep(remaining)
            self._last_call = time.monotonic()


class RateLimitedSearchProvider:
    def __init__(self, inner, *, limiter: MinIntervalRateLimiter) -> None:  # noqa: ANN001
        self._inner = inner
        self._limiter = limiter

    @property
    def name(self) -> str:
        return getattr(self._inner, "name", self._inner.__class__.__name__)

    def search(self, query: str, *, max_results: int, recency_days: int | None = None):
        self._limiter.wait()
        return self._inner.search(query, max_results=max_results, recency_days=recency_days)


class RateLimitedFetcher:
    def __init__(self, inner, *, limiter: MinIntervalRateLimiter) -> None:  # noqa: ANN001
        self._inner = inner
        self._limiter = limiter

    def fetch(self, url: str, *, timeout_s: float, max_bytes: int):
        self._limiter.wait()
        return self._inner.fetch(url, timeout_s=timeout_s, max_bytes=max_bytes)
