from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from research_toolkit.core.interfaces import Clock, IdGenerator
from research_toolkit.site.adapters.storage.filesystem_site_repo import FilesystemSiteRepository
from research_toolkit.site.core.entities import (
    CapturedImage,
    CapturedSnapshots,
    CritiqueOutput,
    CropRect,
    DetectedSection,
    PageAssets,
    SnapOptions,
    Viewport,
)
from research_toolkit.site.use_cases.clone_bundle import CloneBundleRequest, CloneBundleUseCase
from research_toolkit.site.use_cases.critique import CritiqueRequest, CritiqueUseCase
from research_toolkit.site.use_cases.snap import SnapRequest, SnapUseCase


class FakeClock(Clock):
    def now(self) -> datetime:
        return datetime(2026, 2, 8, 12, 0, 0, tzinfo=timezone.utc)


class FakeIdGen(IdGenerator):
    def new_id(self, *, created_at: datetime, query: str) -> str:
        return "siteid123"


class FakeScreenshotEngine:
    name = "fake"

    def capture(self, *, url: str, options: SnapOptions) -> CapturedSnapshots:
        return CapturedSnapshots(
            url=url,
            domain="example.com",
            captured_at=datetime(2026, 2, 8, 12, 0, 1, tzinfo=timezone.utc),
            options=options,
            images=[
                CapturedImage(
                    relative_path=f"snapshots/{options.device}/above-fold.png",
                    content_type="image/png",
                    data=b"PNG",
                )
            ],
            sections=[
                DetectedSection(
                    name="hero",
                    selector="#hero",
                    bbox=CropRect(0, 0, 100, 100),
                )
            ],
            page=PageAssets(
                title="Example",
                final_url=url,
                css_links=["https://example.com/styles.css"],
                css_vars={"--brand": "#000"},
                assets=[
                    {
                        "kind": "image",
                        "url": "https://example.com/a.png",
                        "tag": "img",
                        "attr": "src",
                    }
                ],
                dom_html="<html><body>hi</body></html>",
            ),
        )


class FakeCritiqueEngine:
    name = "fake"

    def critique(
        self, *, session, snapshot_dir: str, rubric: str, model: str, output_format: str
    ) -> CritiqueOutput:
        fmt = "json" if output_format == "json" else "md"
        return CritiqueOutput(rubric=rubric, output_format=fmt, model=model, text="hello\n")


def test_site_snap_persists_session(tmp_path: Path):
    repo = FilesystemSiteRepository(base_dir=tmp_path)
    uc = SnapUseCase(
        engine=FakeScreenshotEngine(),
        repo=repo,
        id_generator=FakeIdGen(),
        clock=FakeClock(),
    )

    options = SnapOptions(
        device="desktop",
        viewport=Viewport(width=1440, height=900),
        full_page=False,
        above_fold=True,
        selector=None,
        selectors=[],
        sections_auto=False,
        crop=None,
        wait_until="load",
        delay_ms=0,
        headers_path=None,
        cookies_path=None,
        image_format="png",
        timeout_ms=10_000,
        save_dom=True,
    )

    res = uc.execute(SnapRequest(url="https://example.com", workspace="default", options=options))
    session_dir = Path(res.session_dir)
    assert (session_dir / "metadata.json").exists()
    assert (session_dir / "sections.json").exists()
    assert (session_dir / "page" / "css_links.json").exists()
    assert (session_dir / "page" / "css_vars.json").exists()
    assert (session_dir / "page" / "assets.json").exists()
    assert (session_dir / "page" / "dom.html").exists()
    assert (session_dir / "snapshots" / "desktop" / "above-fold.png").exists()


def test_site_critique_and_clone_bundle(tmp_path: Path):
    repo = FilesystemSiteRepository(base_dir=tmp_path)

    snap_uc = SnapUseCase(
        engine=FakeScreenshotEngine(),
        repo=repo,
        id_generator=FakeIdGen(),
        clock=FakeClock(),
    )
    options = SnapOptions(
        device="desktop",
        viewport=Viewport(width=1440, height=900),
        full_page=False,
        above_fold=True,
        selector=None,
        selectors=[],
        sections_auto=False,
        crop=None,
        wait_until="load",
        delay_ms=0,
        headers_path=None,
        cookies_path=None,
        image_format="png",
        timeout_ms=10_000,
        save_dom=False,
    )
    snap_res = snap_uc.execute(
        SnapRequest(url="https://example.com", workspace="default", options=options)
    )

    critique_uc = CritiqueUseCase(repo=repo, engine=FakeCritiqueEngine())
    crit_res = critique_uc.execute(
        CritiqueRequest(
            workspace="default",
            session_id=snap_res.session_id,
            domain=None,
            rubric="ux",
            model="test-model",
            output_format="md",
        )
    )
    assert Path(crit_res.critique_path).exists()

    clone_uc = CloneBundleUseCase(repo=repo)
    clone_res = clone_uc.execute(
        CloneBundleRequest(workspace="default", session_id=snap_res.session_id, domain=None)
    )
    out_dir = Path(clone_res.output_dir)
    assert (out_dir / "component_map.json").exists()
    assert (out_dir / "tokens.json").exists()
    assert (out_dir / "PLAN.md").exists()
