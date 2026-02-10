from __future__ import annotations

from dataclasses import dataclass

from research_toolkit.core.entities import ResearchEntry, Source
from research_toolkit.core.interfaces import Fetcher, IdGenerator, LibraryRepository, Summarizer
from research_toolkit.core.util.slug import slugify_topic


@dataclass(frozen=True)
class AddUrlRequest:
    url: str
    topic: str | None = None
    timeout_s: float = 20.0
    max_bytes: int = 300_000


@dataclass(frozen=True)
class AddUrlResult:
    entry_id: str
    topic_slug: str


class AddUrlUseCase:
    def __init__(
        self,
        *,
        fetcher: Fetcher,
        summarizer: Summarizer,
        repo: LibraryRepository,
        id_generator: IdGenerator,
        clock,
    ) -> None:
        self._fetcher = fetcher
        self._summarizer = summarizer
        self._repo = repo
        self._id_gen = id_generator
        self._clock = clock

    def execute(self, request: AddUrlRequest) -> AddUrlResult:
        self._repo.ensure_initialized()
        created_at = self._clock.now()
        entry_id = self._id_gen.new_id(created_at=created_at, query=request.url)
        topic_slug = slugify_topic(request.topic or request.url)

        page = self._fetcher.fetch(
            request.url, timeout_s=request.timeout_s, max_bytes=request.max_bytes
        )
        source = Source(url=request.url, title=page.title)
        summary = self._summarizer.summarize(query=request.url, pages=[page], sources=[source])

        entry = ResearchEntry(
            id=entry_id,
            topic_slug=topic_slug,
            query=request.url,
            created_at=created_at,
            updated_at=created_at,
            summary_markdown=summary.summary_markdown,
            confidence_notes=summary.confidence_notes,
            citations=summary.citations,
            tags=[],
            plan_markdown=summary.plan_markdown,
        )
        self._repo.save_entry(entry, pages=[page], save_raw=True)
        return AddUrlResult(entry_id=entry_id, topic_slug=topic_slug)
