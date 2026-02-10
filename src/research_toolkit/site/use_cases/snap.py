from __future__ import annotations

from dataclasses import dataclass

from research_toolkit.core.interfaces import Clock, IdGenerator
from research_toolkit.site.core.entities import SiteSession
from research_toolkit.site.core.interfaces import SiteRepository, SiteScreenshotEngine
from research_toolkit.site.infra.url_util import domain_from_url


@dataclass(frozen=True)
class SnapRequest:
    url: str
    workspace: str
    options: object


@dataclass(frozen=True)
class SnapResult:
    session_id: str
    session_dir: str
    domain: str


class SnapUseCase:
    def __init__(
        self,
        *,
        engine: SiteScreenshotEngine,
        repo: SiteRepository,
        id_generator: IdGenerator,
        clock: Clock,
    ) -> None:
        self._engine = engine
        self._repo = repo
        self._id_gen = id_generator
        self._clock = clock

    def execute(self, request: SnapRequest) -> SnapResult:
        self._repo.ensure_initialized()
        created_at = self._clock.now()
        session_id = self._id_gen.new_id(created_at=created_at, query=f"site:{request.url}")
        domain = domain_from_url(request.url)

        session = SiteSession(
            id=session_id,
            workspace=request.workspace,
            domain=domain,
            created_at=created_at,
            url=request.url,
            options={},
        )
        captured = self._engine.capture(url=request.url, options=request.options)
        session_dir = self._repo.save_snapshots(session=session, captured=captured)
        return SnapResult(session_id=session_id, session_dir=session_dir, domain=domain)
