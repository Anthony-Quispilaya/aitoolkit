from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from research_toolkit.site.core.entities import CritiqueOutput, SiteSession
from research_toolkit.site.core.interfaces import SiteCritiqueEngine, SiteRepository


@dataclass(frozen=True)
class CritiqueRequest:
    workspace: str
    session_id: str | None
    domain: str | None
    rubric: str
    model: str
    output_format: str


@dataclass(frozen=True)
class CritiqueResult:
    session_dir: str
    critique_path: str


class CritiqueUseCase:
    def __init__(self, *, repo: SiteRepository, engine: SiteCritiqueEngine) -> None:
        self._repo = repo
        self._engine = engine

    def execute(self, request: CritiqueRequest) -> CritiqueResult:
        session_dir = None
        if request.session_id:
            session_dir = self._repo.get_session_dir(
                workspace=request.workspace,
                session_id=request.session_id,
            )
        if not session_dir:
            session_dir = self._repo.latest_session_dir(
                workspace=request.workspace,
                domain=request.domain,
            )
        if not session_dir:
            raise KeyError("No site session found to critique")

        domain = request.domain or "unknown"
        url = ""
        created_at = datetime.now(timezone.utc)
        try:
            meta_path = Path(session_dir) / "metadata.json"
            if meta_path.exists():
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                domain = str(meta.get("domain") or domain)
                url = str(meta.get("url") or url)
        except Exception:
            pass

        session = SiteSession(
            id=request.session_id or "latest",
            workspace=request.workspace,
            domain=domain,
            created_at=created_at,
            url=url,
            options={},
        )

        critique: CritiqueOutput = self._engine.critique(
            session=session,
            snapshot_dir=session_dir,
            rubric=request.rubric,
            model=request.model,
            output_format=request.output_format,
        )

        path = self._repo.save_critique(session_dir=session_dir, critique=critique)
        return CritiqueResult(session_dir=session_dir, critique_path=path)
