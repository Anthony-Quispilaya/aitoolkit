from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from research_toolkit.infra.redaction import redact_text
from research_toolkit.site.core.entities import CapturedSnapshots, CritiqueOutput, SiteSession
from research_toolkit.site.core.interfaces import SiteRepository
from research_toolkit.site.infra.url_util import domain_from_url


def _dt_to_iso(dt: datetime) -> str:
    return dt.replace(microsecond=0).isoformat() + "Z"


class FilesystemSiteRepository(SiteRepository):
    """Filesystem storage for site sessions.

    Layout:
      research_library/
        sites/
          workspaces/<workspace>/<domain>/<timestamp>_<id>/...
    """

    def __init__(self, *, base_dir: Path) -> None:
        self._base_dir = base_dir

    @property
    def _sites_dir(self) -> Path:
        return self._base_dir / "sites" / "workspaces"

    def ensure_initialized(self) -> None:
        self._sites_dir.mkdir(parents=True, exist_ok=True)

    def _domain_dir(self, *, workspace: str, domain: str) -> Path:
        return self._sites_dir / workspace / domain

    def save_snapshots(self, *, session: SiteSession, captured: CapturedSnapshots) -> str:
        self.ensure_initialized()

        ts = session.created_at.replace(microsecond=0).strftime("%Y-%m-%dT%H%M%SZ")
        session_dir = (
            self._domain_dir(workspace=session.workspace, domain=session.domain)
            / f"{ts}_{session.id}"
        )
        session_dir.mkdir(parents=True, exist_ok=True)

        # Metadata
        meta = {
            "id": session.id,
            "workspace": session.workspace,
            "domain": session.domain,
            "url": session.url,
            "created_at": _dt_to_iso(session.created_at),
            "engine": getattr(captured, "engine", None),
            "options": {
                "device": captured.options.device,
                "viewport": {
                    "width": captured.options.viewport.width,
                    "height": captured.options.viewport.height,
                    "device_scale_factor": captured.options.viewport.device_scale_factor,
                },
                "full_page": captured.options.full_page,
                "above_fold": captured.options.above_fold,
                "selector": captured.options.selector,
                "sections_auto": captured.options.sections_auto,
                "wait_until": captured.options.wait_until,
                "delay_ms": captured.options.delay_ms,
                "image_format": captured.options.image_format,
                "timeout_ms": captured.options.timeout_ms,
                "save_dom": captured.options.save_dom,
            },
        }
        (session_dir / "metadata.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

        # Snapshots + page
        snapshots_dir = session_dir / "snapshots"
        page_dir = session_dir / "page"
        critique_dir = session_dir / "critique"
        clone_dir = session_dir / "clone_bundle"
        snapshots_dir.mkdir(parents=True, exist_ok=True)
        page_dir.mkdir(parents=True, exist_ok=True)
        critique_dir.mkdir(parents=True, exist_ok=True)
        clone_dir.mkdir(parents=True, exist_ok=True)

        (page_dir / "url.txt").write_text(session.url + "\n", encoding="utf-8")

        # Sections index
        sections_payload = []
        for s in captured.sections:
            sections_payload.append(
                {
                    "name": s.name,
                    "selector": s.selector,
                    "bbox": (
                        {"x": s.bbox.x, "y": s.bbox.y, "w": s.bbox.w, "h": s.bbox.h}
                        if s.bbox
                        else None
                    ),
                }
            )
        (session_dir / "sections.json").write_text(
            json.dumps({"sections": sections_payload}, indent=2),
            encoding="utf-8",
        )

        # Write captured images
        for img in captured.images:
            out_path = session_dir / img.relative_path
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_bytes(img.data)

        # Page assets
        (page_dir / "css_links.json").write_text(
            json.dumps(captured.page.css_links, indent=2),
            encoding="utf-8",
        )
        (page_dir / "css_vars.json").write_text(
            json.dumps(captured.page.css_vars, indent=2),
            encoding="utf-8",
        )
        (page_dir / "assets.json").write_text(
            json.dumps(captured.page.assets, indent=2),
            encoding="utf-8",
        )
        if captured.page.title:
            (page_dir / "title.txt").write_text(
                redact_text(captured.page.title) + "\n",
                encoding="utf-8",
            )
        if captured.page.final_url:
            (page_dir / "final_url.txt").write_text(
                captured.page.final_url + "\n",
                encoding="utf-8",
            )
        if captured.page.dom_html and captured.options.save_dom:
            (page_dir / "dom.html").write_text(
                redact_text(captured.page.dom_html),
                encoding="utf-8",
            )

        return str(session_dir)

    def latest_session_dir(self, *, workspace: str, domain: str | None = None) -> str | None:
        self.ensure_initialized()
        ws_dir = self._sites_dir / workspace
        if not ws_dir.exists():
            return None

        candidates: list[Path] = []
        domains = [domain] if domain else [p.name for p in ws_dir.iterdir() if p.is_dir()]
        for d in domains:
            dom_dir = ws_dir / d
            if not dom_dir.exists():
                continue
            for session_dir in dom_dir.iterdir():
                if session_dir.is_dir() and (session_dir / "metadata.json").exists():
                    candidates.append(session_dir)

        if not candidates:
            return None
        candidates.sort(key=lambda p: p.name, reverse=True)
        return str(candidates[0])

    def latest_session_dir_for_device(
        self,
        *,
        workspace: str,
        domain: str,
        device: str,
    ) -> str | None:
        self.ensure_initialized()
        dom = domain_from_url(domain) if "://" in domain else domain
        dom_dir = self._domain_dir(workspace=workspace, domain=dom)
        if not dom_dir.exists():
            return None

        candidates: list[Path] = []
        for session_dir in dom_dir.iterdir():
            if not session_dir.is_dir():
                continue
            meta_path = session_dir / "metadata.json"
            if not meta_path.exists():
                continue
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
            except Exception:
                continue
            opts = meta.get("options") if isinstance(meta, dict) else None
            dev = None
            if isinstance(opts, dict):
                dev = str(opts.get("device") or "").strip().lower()
            if dev != str(device or "").strip().lower():
                continue
            candidates.append(session_dir)

        if not candidates:
            return None
        candidates.sort(key=lambda p: p.name, reverse=True)
        return str(candidates[0])

    def get_session_dir(self, *, workspace: str, session_id: str) -> str | None:
        self.ensure_initialized()
        ws_dir = self._sites_dir / workspace
        if not ws_dir.exists():
            return None
        for dom_dir in ws_dir.iterdir():
            if not dom_dir.is_dir():
                continue
            for session_dir in dom_dir.iterdir():
                if session_dir.is_dir() and session_dir.name.endswith(f"_{session_id}"):
                    return str(session_dir)
        return None

    def save_critique(self, *, session_dir: str, critique: CritiqueOutput) -> str:
        p = Path(session_dir)
        out_dir = p / "critique"
        out_dir.mkdir(parents=True, exist_ok=True)

        ext = "md" if critique.output_format == "md" else "json"
        filename = f"{critique.model}_{critique.rubric}.{ext}".replace("/", "-")
        out_path = out_dir / filename
        out_path.write_text(redact_text(critique.text), encoding="utf-8")
        return str(out_path)
