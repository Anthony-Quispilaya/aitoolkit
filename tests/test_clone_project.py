from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import pytest

from research_toolkit.infra.clock import UtcClock
from research_toolkit.infra.id_gen import DeterministicIdGenerator
from research_toolkit.site.core.entities import SnapOptions, Viewport
from research_toolkit.site.use_cases.clone_project import CloneProjectRequest, CloneProjectUseCase


@dataclass(frozen=True)
class _FakeSnapResult:
    session_id: str
    domain: str
    session_dir: str


class _FakeSnapUseCase:
    def __init__(self, *, base_dir: Path) -> None:
        self._base_dir = base_dir
        self._counter = 0

    def execute(self, request):  # noqa: ANN001
        self._counter += 1
        session_id = f"sess{self._counter:02d}"
        domain = "example.com"
        session_dir = self._base_dir / domain / f"2026-02-08T000000Z_{session_id}"
        (session_dir / "page").mkdir(parents=True, exist_ok=True)
        (session_dir / "snapshots").mkdir(parents=True, exist_ok=True)

        # Create minimal required snapshot images for snapshot-driven cloning.
        # We write a tiny valid 1x1 PNG (no Pillow dependency).
        png_1x1 = (
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
            b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDAT\x08\xd7c\xf8\xff\xff?\x00\x05\xfe\x02\xfeA\x8f\x9e\x9f\x00\x00\x00\x00IEND\xaeB`\x82"
        )
        device = getattr(getattr(request, "options", None), "device", "desktop")
        snap_dev_dir = session_dir / "snapshots" / str(device)
        snap_dev_dir.mkdir(parents=True, exist_ok=True)
        (snap_dev_dir / "above-fold.png").write_bytes(png_1x1)
        (snap_dev_dir / "full.png").write_bytes(png_1x1)

        (session_dir / "metadata.json").write_text(
            json.dumps({"url": request.url, "domain": domain, "id": session_id}, indent=2),
            encoding="utf-8",
        )
        (session_dir / "sections.json").write_text(
            json.dumps({"sections": [{"name": "hero", "selector": "main > section"}]}, indent=2),
            encoding="utf-8",
        )
        (session_dir / "page" / "css_vars.json").write_text(
            json.dumps({"--brand-color": "#ff0000"}, indent=2),
            encoding="utf-8",
        )
        (session_dir / "page" / "css_links.json").write_text(
            json.dumps(["https://example.com/app.css"], indent=2),
            encoding="utf-8",
        )
        (session_dir / "page" / "assets.json").write_text(
            json.dumps([{"type": "img", "url": "https://example.com/a.png"}], indent=2),
            encoding="utf-8",
        )

        return _FakeSnapResult(session_id=session_id, domain=domain, session_dir=str(session_dir))


class _FixedClock(UtcClock):
    def now(self) -> datetime:  # type: ignore[override]
        return datetime(2026, 2, 8, 0, 0, 0, tzinfo=timezone.utc)


class _FakeRepo:
    def latest_session_dir_for_device(
        self, *, workspace: str, domain: str, device: str
    ) -> str | None:  # noqa: ARG002
        return None


def test_clone_project_generates_runnable_site(tmp_path: Path) -> None:
    project_root = tmp_path

    fake_snap = _FakeSnapUseCase(base_dir=tmp_path / "sessions")
    uc = CloneProjectUseCase(
        snap_uc=fake_snap,  # type: ignore[arg-type]
        repo=_FakeRepo(),  # type: ignore[arg-type]
        id_generator=DeterministicIdGenerator(),
        clock=_FixedClock(),
    )

    res = uc.execute(
        CloneProjectRequest(
            workspace="default",
            url="https://example.com",
            project_root=project_root,
            include_css_hints=True,
            snap=True,
            use_gemini=False,
            iterations=1,
            similarity_threshold=0.0,
            devices=["desktop", "mobile"],
            sections="auto",
        )
    )

    clone_dir = Path(res.clone_dir)
    assert clone_dir.exists()
    # Runnable project lives under clone/ (root index.html/styles.css may be symlinks for back-compat)
    assert (clone_dir / "clone" / "index.html").exists()
    assert (clone_dir / "clone" / "styles.css").exists()
    assert (clone_dir / "index.html").exists()
    assert (clone_dir / "styles.css").exists()

    # Bundle files required by spec
    assert (clone_dir / "clone_plan.md").exists()
    assert (clone_dir / "components.json").exists()
    assert (clone_dir / "tokens.json").exists()
    assert (clone_dir / "assets.json").exists()
    assert (clone_dir / "clone.json").exists()

    # Validation report is expected
    assert (clone_dir / "validation" / "similarity_report.json").exists()
    assert (clone_dir / "validation" / "validation_report.json").exists()
    assert (clone_dir / "validation_report.json").exists()
    assert (clone_dir / "iteration_log.md").exists()

    # Reference snapshots are materialized into the clone output
    assert (clone_dir / "snapshots" / "desktop" / "above-fold.png").exists()
    assert (clone_dir / "snapshots" / "mobile" / "above-fold.png").exists()

    # Basic sanity: includes the expected section wrapper used by the validator
    html = (clone_dir / "index.html").read_text(encoding="utf-8")
    assert "rtk-section" in html


@pytest.mark.parametrize(
    "device",
    ["desktop", "mobile"],
)
def test_fake_snap_inputs_shape(device: str) -> None:
    # Quick smoke: entities referenced by CloneProjectUseCase imports are available
    _ = SnapOptions(
        device=device,
        viewport=Viewport(width=1, height=1, device_scale_factor=1),
        full_page=True,
        above_fold=True,
        selector=None,
        selectors=[],
        sections_auto=True,
        crop=None,
        wait_until="load",
        delay_ms=0,
        headers_path=None,
        cookies_path=None,
        image_format="png",
        timeout_ms=1,
        save_dom=False,
    )
