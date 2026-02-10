from __future__ import annotations

from dataclasses import dataclass

from research_toolkit.core.entities import ResearchEntry, Source
from research_toolkit.core.interfaces import (
    Fetcher,
    IdGenerator,
    LibraryRepository,
    SearchProvider,
    Summarizer,
)
from research_toolkit.core.util.slug import slugify_topic


@dataclass(frozen=True)
class DeepResearchRequest:
    query: str
    max_sources: int = 20
    depth: int = 3
    recency_days: int | None = 30
    include_official_only: bool = False
    save_raw: bool = False
    timeout_s: float = 25.0
    max_bytes: int = 400_000


@dataclass(frozen=True)
class DeepResearchResult:
    entry_id: str
    topic_slug: str


def _decompose_query(query: str, depth: int) -> list[str]:
    q = query.strip()
    variants = [q]
    # Simple decomposition heuristics (provider-agnostic)
    variants.append(f"{q} official documentation")
    variants.append(f"{q} latest changes")
    variants.append(f"{q} pitfalls")
    variants.append(f"{q} implementation notes")
    # Depth controls how many of these we use
    depth = max(1, min(6, int(depth)))
    return variants[:depth]


def _quality_score(url: str, title: str | None) -> float:
    u = (url or "").lower()
    t = (title or "").lower()
    if any(x in u for x in ["docs.", "/docs", "/documentation", "developer", "api"]):
        return 0.9
    if any(x in u for x in [".gov/", "nist.gov", "who.int", "ietf.org", "w3.org"]):
        return 0.88
    if any(x in u for x in ["wikipedia.org"]):
        return 0.82
    if any(x in u for x in ["github.com", "gitlab.com"]):
        return 0.75
    if any(x in u for x in ["medium.com", "substack.com"]):
        return 0.55
    if "blog" in u or "blog" in t:
        return 0.6
    return 0.65


def _rank_sources(query: str, sources: list[Source]) -> list[Source]:
    q = query.lower()

    def score(s: Source) -> float:
        base = _quality_score(s.url, s.title)
        text = f"{s.title or ''} {s.snippet or ''}".lower()
        overlap = 0.0
        for token in [t for t in q.split() if len(t) > 3][:8]:
            if token in text:
                overlap += 0.03
        return min(1.0, base + overlap)

    ranked = []
    for s in sources:
        ranked.append(
            Source(
                url=s.url,
                title=s.title,
                snippet=s.snippet,
                provider=s.provider,
                quality_score=score(s),
                retrieved_at=s.retrieved_at,
                content_hash=s.content_hash,
            )
        )

    ranked.sort(key=lambda x: x.quality_score or 0.0, reverse=True)
    # Deduplicate by url
    seen: set[str] = set()
    unique: list[Source] = []
    for s in ranked:
        key = s.url.split("#", 1)[0]
        if key in seen:
            continue
        seen.add(key)
        unique.append(s)
    return unique


class DeepResearchUseCase:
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

    def execute(self, request: DeepResearchRequest) -> DeepResearchResult:
        self._repo.ensure_initialized()
        created_at = self._clock.now()
        entry_id = self._id_gen.new_id(created_at=created_at, query=request.query)
        topic_slug = slugify_topic(request.query)

        subqueries = _decompose_query(request.query, request.depth)

        collected: list[Source] = []
        for sq in subqueries:
            try:
                collected.extend(
                    self._search.search(
                        sq,
                        max_results=max(5, request.max_sources // max(1, len(subqueries))),
                        recency_days=request.recency_days,
                    )
                )
            except Exception:
                continue

        ranked = _rank_sources(request.query, collected)
        if request.include_official_only:
            ranked = [s for s in ranked if (s.quality_score or 0.0) >= 0.8]

        ranked = ranked[: request.max_sources]

        pages = []
        for source in ranked:
            try:
                pages.append(
                    self._fetcher.fetch(
                        source.url, timeout_s=request.timeout_s, max_bytes=request.max_bytes
                    )
                )
            except Exception:
                continue

        summary = self._summarizer.summarize(query=request.query, pages=pages, sources=ranked)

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
            entry_type="research",
            extra={
                "depth": request.depth,
                "recency_days": request.recency_days,
                "include_official_only": request.include_official_only,
                "max_sources": request.max_sources,
            },
        )
        self._repo.save_entry(entry, pages=pages, save_raw=request.save_raw)
        return DeepResearchResult(entry_id=entry_id, topic_slug=topic_slug)
