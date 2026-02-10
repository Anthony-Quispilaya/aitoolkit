from __future__ import annotations

from datetime import datetime, timezone

try:
    # New package name
    from ddgs import DDGS  # type: ignore
except Exception:  # noqa: BLE001
    # Back-compat fallback
    from duckduckgo_search import DDGS  # type: ignore

from research_toolkit.core.entities import Source


class DuckDuckGoSearchProvider:
    name = "duckduckgo"

    def search(
        self, query: str, *, max_results: int, recency_days: int | None = None
    ) -> list[Source]:
        results: list[Source] = []
        retrieved_at = datetime.now(timezone.utc)

        timelimit = None
        if recency_days is not None:
            if recency_days <= 1:
                timelimit = "d"
            elif recency_days <= 7:
                timelimit = "w"
            elif recency_days <= 31:
                timelimit = "m"
            else:
                timelimit = "y"
        with DDGS() as ddgs:
            kwargs = {"max_results": max_results}
            if timelimit:
                kwargs["timelimit"] = timelimit
            for r in ddgs.text(query, **kwargs):
                url = r.get("href") or r.get("url")
                if not url:
                    continue
                results.append(
                    Source(
                        url=url,
                        title=r.get("title"),
                        snippet=r.get("body"),
                        provider=self.name,
                        quality_score=None,
                        retrieved_at=retrieved_at,
                    )
                )
        return results
