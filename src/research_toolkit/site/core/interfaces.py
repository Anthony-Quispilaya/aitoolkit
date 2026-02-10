from __future__ import annotations

from typing import Protocol

from research_toolkit.site.core.entities import CapturedSnapshots, CritiqueOutput, SiteSession


class SiteScreenshotEngine(Protocol):
    name: str

    def capture(self, *, url: str, options) -> CapturedSnapshots:  # noqa: ANN001
        ...


class SiteCritiqueEngine(Protocol):
    name: str

    def critique(
        self,
        *,
        session: SiteSession,
        snapshot_dir: str,
        rubric: str,
        model: str,
        output_format: str,
    ) -> CritiqueOutput:
        ...


class SiteRepository(Protocol):
    def ensure_initialized(self) -> None:
        ...

    def save_snapshots(self, *, session: SiteSession, captured: CapturedSnapshots) -> str:
        """Persist a snapshot session and return the absolute session directory."""

    def latest_session_dir(self, *, workspace: str, domain: str | None = None) -> str | None:
        ...

    def latest_session_dir_for_device(
        self,
        *,
        workspace: str,
        domain: str,
        device: str,
    ) -> str | None:
        ...

    def get_session_dir(self, *, workspace: str, session_id: str) -> str | None:
        ...

    def save_critique(self, *, session_dir: str, critique: CritiqueOutput) -> str:
        ...
