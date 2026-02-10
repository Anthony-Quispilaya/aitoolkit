from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from research_toolkit.adapters.storage.filesystem_repo import FilesystemLibraryRepository
from research_toolkit.core.entities import ReviewInput, ReviewReport
from research_toolkit.use_cases.review_artifacts import (
    ReviewArtifactsRequest,
    ReviewArtifactsUseCase,
)
from research_toolkit.use_cases.show_entry import ShowEntryRequest, ShowEntryUseCase


class FakeClock:
    def now(self) -> datetime:
        return datetime(2026, 2, 8, 12, 0, 0, tzinfo=timezone.utc)


class FakeIdGen:
    def new_id(self, *, created_at: datetime, query: str) -> str:
        return "reviewdeadbeef"


class FakeReviewer:
    name = "fake"

    def review(
        self,
        *,
        inputs: list[ReviewInput],
        goal: str,
        rubric: str,
        model: str,
        output_format: str,
        context: dict,
    ) -> ReviewReport:
        return ReviewReport(
            id=str(context.get("review_id") or "x"),
            created_at=context.get("created_at") or datetime.now(timezone.utc),
            goal=goal,
            rubric=rubric,
            model=model,
            artifacts=inputs,
            report_markdown=f"# Review\n\nGoal: {goal}\n",
            findings=[],
            checklist=[],
            extra={"output_format": output_format},
        )


def test_review_store_show(tmp_path: Path):
    # Create a small artifact file
    artifact = tmp_path / "artifact.txt"
    artifact.write_text("hello", encoding="utf-8")

    repo = FilesystemLibraryRepository(base_dir=tmp_path, workspace="default")
    uc = ReviewArtifactsUseCase(
        reviewer=FakeReviewer(),
        repo=repo,
        id_generator=FakeIdGen(),
        clock=FakeClock(),
    )

    res = uc.execute(
        ReviewArtifactsRequest(
            paths=[str(artifact)],
            goal="Check this artifact",
            rubric="Be helpful",
            model="fake-model",
            output_format="markdown",
            topic="reviews",
        )
    )

    show = ShowEntryUseCase(repo)
    data = show.execute(ShowEntryRequest(entry_id=res.entry_id))
    assert data["metadata"]["entry_type"] == "review"
    assert "Check this artifact" in data["summary_markdown"]
