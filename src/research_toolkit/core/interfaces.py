from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from research_toolkit.core.entities import ResearchEntry, ReviewInput, ReviewReport, Source


@dataclass(frozen=True)
class PageContent:
    url: str
    final_url: str | None
    fetched_at: datetime
    title: str | None
    text: str
    content_type: str | None = None
    status_code: int | None = None
    content_hash: str | None = None
    raw_html: str | None = None


class SearchProvider(Protocol):
    name: str

    def search(
        self,
        query: str,
        *,
        max_results: int,
        recency_days: int | None = None,
    ) -> list[Source]: ...


class Fetcher(Protocol):
    def fetch(self, url: str, *, timeout_s: float, max_bytes: int) -> PageContent: ...


@dataclass(frozen=True)
class SummaryResult:
    summary_markdown: str
    confidence_notes: str
    citations: list[Source]
    plan_markdown: str | None = None


class Summarizer(Protocol):
    name: str

    def summarize(
        self, *, query: str, pages: list[PageContent], sources: list[Source]
    ) -> SummaryResult: ...


class LibraryRepository(Protocol):
    def ensure_initialized(self) -> None: ...

    def save_entry(
        self,
        entry: ResearchEntry,
        *,
        pages: list[PageContent],
        save_raw: bool,
    ) -> None: ...

    def list_entries(self) -> list[dict]: ...

    def get_entry(self, entry_id: str) -> dict: ...


class Clock(Protocol):
    def now(self) -> datetime: ...


class IdGenerator(Protocol):
    def new_id(self, *, created_at: datetime, query: str) -> str: ...


class Env(Protocol):
    def get(self, key: str) -> str | None: ...


class ConnectivityChecker(Protocol):
    def check(self) -> tuple[bool, str]: ...


class ArtifactReviewer(Protocol):
    name: str

    def review(
        self,
        *,
        inputs: list[ReviewInput],
        goal: str,
        rubric: str,
        model: str,
        output_format: str,
        context: dict,
    ) -> ReviewReport: ...
