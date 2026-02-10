from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

DeviceName = Literal["desktop", "mobile", "tablet"]
WaitUntil = Literal["networkidle", "load", "domcontentloaded"]
ImageFormat = Literal["png", "webp"]


@dataclass(frozen=True)
class Viewport:
    width: int
    height: int
    device_scale_factor: int = 1


@dataclass(frozen=True)
class CropRect:
    x: int
    y: int
    w: int
    h: int


@dataclass(frozen=True)
class NamedSelector:
    name: str
    selector: str


@dataclass(frozen=True)
class DetectedSection:
    name: str
    selector: str | None
    bbox: CropRect | None


@dataclass(frozen=True)
class CapturedImage:
    relative_path: str
    content_type: str
    data: bytes


@dataclass(frozen=True)
class PageAssets:
    css_links: list[str] = field(default_factory=list)
    assets: list[dict[str, Any]] = field(default_factory=list)
    css_vars: dict[str, str] = field(default_factory=dict)
    title: str | None = None
    final_url: str | None = None
    dom_html: str | None = None


@dataclass(frozen=True)
class SnapOptions:
    device: DeviceName
    viewport: Viewport
    full_page: bool
    above_fold: bool
    selector: str | None
    selectors: list[NamedSelector]
    sections_auto: bool
    crop: CropRect | None
    wait_until: WaitUntil
    delay_ms: int
    headers_path: str | None
    cookies_path: str | None
    image_format: ImageFormat
    timeout_ms: int
    save_dom: bool


@dataclass(frozen=True)
class CapturedSnapshots:
    url: str
    domain: str
    captured_at: datetime
    options: SnapOptions
    images: list[CapturedImage]
    sections: list[DetectedSection]
    page: PageAssets


@dataclass(frozen=True)
class SiteSession:
    id: str
    workspace: str
    domain: str
    created_at: datetime
    url: str
    options: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class CritiqueOutput:
    rubric: str
    output_format: Literal["md", "json"]
    model: str
    text: str


@dataclass(frozen=True)
class CloneBundleResult:
    output_dir: str
    session_dir: str
