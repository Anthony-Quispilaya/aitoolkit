from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


@dataclass(frozen=True)
class Source:
    url: str
    title: str | None = None
    snippet: str | None = None
    provider: str | None = None
    quality_score: float | None = None
    retrieved_at: datetime | None = None
    content_hash: str | None = None


@dataclass
class ResearchEntry:
    id: str
    topic_slug: str
    query: str
    created_at: datetime
    updated_at: datetime
    summary_markdown: str
    confidence_notes: str
    citations: list[Source] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    plan_markdown: str | None = None
    entry_type: str = "research"  # research|review|other
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ReviewInput:
    path: str
    mime_type: str


@dataclass
class ReviewReport:
    id: str
    created_at: datetime
    goal: str
    rubric: str
    model: str
    artifacts: list[ReviewInput]
    report_markdown: str
    findings: list[dict] = field(default_factory=list)
    checklist: list[dict] = field(default_factory=list)
    extra: dict[str, Any] = field(default_factory=dict)
