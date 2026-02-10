from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from research_toolkit.adapters.storage.filesystem_repo import FilesystemLibraryRepository
from research_toolkit.core.entities import Source
from research_toolkit.core.interfaces import PageContent, SummaryResult
from research_toolkit.use_cases.search import SearchRequest, SearchUseCase
from research_toolkit.use_cases.show_entry import ShowEntryRequest, ShowEntryUseCase


class FakeClock:
    def now(self) -> datetime:
        return datetime(2026, 2, 8, 12, 0, 0, tzinfo=timezone.utc)


class FakeIdGen:
    def new_id(self, *, created_at: datetime, query: str) -> str:
        return "deadbeefcafe"


class FakeSearch:
    name = "fake"

    def search(self, query: str, *, max_results: int):
        return [
            Source(url="https://example.com", title="Example", snippet="Hi", provider=self.name)
        ]


class FakeFetcher:
    def fetch(self, url: str, *, timeout_s: float, max_bytes: int) -> PageContent:
        return PageContent(
            url=url,
            final_url=url,
            fetched_at=datetime(2026, 2, 8, 12, 0, 1, tzinfo=timezone.utc),
            title="Example",
            text="Example page content about the query.",
            content_type="text/html",
            status_code=200,
            content_hash="hash",
            raw_html="<html><title>Example</title><body>Example</body></html>",
        )


class FakeSummarizer:
    name = "fake"

    def summarize(
        self, *, query: str, pages: list[PageContent], sources: list[Source]
    ) -> SummaryResult:
        return SummaryResult(
            summary_markdown=f"# Summary\n\nQuery: {query}\n",
            confidence_notes="ok",
            citations=sources,
            plan_markdown="# Plan\n",
        )


def test_search_store_show(tmp_path: Path):
    repo = FilesystemLibraryRepository(base_dir=tmp_path, workspace="default")
    uc = SearchUseCase(
        search_provider=FakeSearch(),
        fetcher=FakeFetcher(),
        summarizer=FakeSummarizer(),
        repo=repo,
        id_generator=FakeIdGen(),
        clock=FakeClock(),
    )

    res = uc.execute(SearchRequest(query="test query", max_sources=1))
    assert res.entry_id == "deadbeefcafe"

    show = ShowEntryUseCase(repo)
    data = show.execute(ShowEntryRequest(entry_id=res.entry_id))
    assert data["metadata"]["id"] == "deadbeefcafe"
    assert "test query" in data["summary_markdown"]
