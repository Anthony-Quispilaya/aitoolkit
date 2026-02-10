from __future__ import annotations

from dataclasses import dataclass

from research_toolkit.core.entities import ResearchEntry
from research_toolkit.core.interfaces import (
    Fetcher,
    IdGenerator,
    LibraryRepository,
    SearchProvider,
    Summarizer,
)
from research_toolkit.core.util.slug import slugify_topic


@dataclass(frozen=True)
class SearchRequest:
    query: str
    max_sources: int = 5
    timeout_s: float = 20.0
    max_bytes: int = 300_000


@dataclass(frozen=True)
class SearchResult:
    entry_id: str
    topic_slug: str


class SearchUseCase:
    def __init__(
        self,
        *,
        search_provider: SearchProvider,
        fetcher: Fetcher,
        summarizer: Summarizer,
        repo: LibraryRepository,
        id_generator: IdGenerator,
        clock,
    ) -> None:
        self._search = search_provider
        self._fetcher = fetcher
        self._summarizer = summarizer
        self._repo = repo
        self._id_gen = id_generator
        self._clock = clock

    def execute(self, request: SearchRequest) -> SearchResult:
        self._repo.ensure_initialized()

        created_at = self._clock.now()
        entry_id = self._id_gen.new_id(created_at=created_at, query=request.query)
        topic_slug = slugify_topic(request.query)

        try:
            sources = self._search.search(request.query, max_results=request.max_sources)
        except Exception:
            sources = []
        pages = []
        for source in sources:
            try:
                pages.append(
                    self._fetcher.fetch(
                        source.url,
                        timeout_s=request.timeout_s,
                        max_bytes=request.max_bytes,
                    )
                )
            except Exception:
                # Fetch failures are tolerated; summarizer will note missing info
                continue

        summary = self._summarizer.summarize(query=request.query, pages=pages, sources=sources)

        entry = ResearchEntry(
            id=entry_id,
            topic_slug=topic_slug,
            query=request.query,
            created_at=created_at,
            updated_at=created_at,
            summary_markdown=summary.summary_markdown,
            confidence_notes=summary.confidence_notes,
            citations=summary.citations,
            tags=[],
            plan_markdown=summary.plan_markdown,
        )
        self._repo.save_entry(entry, pages=pages, save_raw=True)
        return SearchResult(entry_id=entry_id, topic_slug=topic_slug)
