from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from research_toolkit.site.core.entities import CloneBundleResult
from research_toolkit.site.core.interfaces import SiteRepository


@dataclass(frozen=True)
class CloneBundleRequest:
    workspace: str
    session_id: str | None
    domain: str | None


class CloneBundleUseCase:
    def __init__(self, *, repo: SiteRepository) -> None:
        self._repo = repo

    def execute(self, request: CloneBundleRequest) -> CloneBundleResult:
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
            raise KeyError("No site session found to clone")

        session_path = Path(session_dir)
        out_dir = session_path / "clone_bundle"
        out_dir.mkdir(parents=True, exist_ok=True)

        meta = {}
        sections = {}
        css_vars = {}
        css_links = []
        try:
            meta_path = session_path / "metadata.json"
            if meta_path.exists():
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except Exception:
            meta = {}

        try:
            sections_path = session_path / "sections.json"
            if sections_path.exists():
                sections = json.loads(sections_path.read_text(encoding="utf-8"))
        except Exception:
            sections = {}

        try:
            css_vars_path = session_path / "page" / "css_vars.json"
            if css_vars_path.exists():
                css_vars = json.loads(css_vars_path.read_text(encoding="utf-8"))
        except Exception:
            css_vars = {}

        try:
            css_links_path = session_path / "page" / "css_links.json"
            if css_links_path.exists():
                css_links = json.loads(css_links_path.read_text(encoding="utf-8"))
        except Exception:
            css_links = []

        # Component map from detected sections (no copyrighted markup/assets copied)
        items = []
        for s in (sections.get("sections") or []) if isinstance(sections, dict) else []:
            if not isinstance(s, dict):
                continue
            name = str(s.get("name") or "section")
            selector = s.get("selector")

            suggested_component = "".join(
                [
                    part.capitalize()
                    for part in name.replace("-", "_").split("_")
                    if part
                ]
            )
            items.append(
                {
                    "name": name,
                    "selector": selector,
                    "suggested_component": suggested_component,
                }
            )

        (out_dir / "component_map.json").write_text(
            json.dumps({"components": items}, indent=2),
            encoding="utf-8",
        )

        (out_dir / "tokens.json").write_text(
            json.dumps(
                {
                    "css_vars": css_vars if isinstance(css_vars, dict) else {},
                    "css_links": css_links if isinstance(css_links, list) else [],
                    "notes": [
                        "Token extraction is best-effort. Values may be incomplete.",
                        (
                            "Do not copy third-party assets; re-create structure and styles "
                            "from scratch."
                        ),
                    ],
                },
                indent=2,
            ),
            encoding="utf-8",
        )

        url = str(meta.get("url") or "")
        domain = str(meta.get("domain") or "")
        (out_dir / "PLAN.md").write_text(
            "\n".join(
                [
                    "# Clone bundle plan",
                    "",
                    "This bundle is a *build plan* (no copying of third-party assets or source).",
                    "",
                    f"- URL: {url}" if url else "- URL: (unknown)",
                    f"- Domain: {domain}" if domain else "- Domain: (unknown)",
                    "",
                    "## Steps",
                    "1. Recreate the layout skeleton (header/nav, hero, main sections, footer).",
                    "2. Implement responsive behavior (desktop + mobile).",
                    "3. Define design tokens (use `tokens.json` as a starting point).",
                    "4. Build reusable components from `component_map.json`.",
                    "5. Replace all imagery/icons with licensed or custom assets.",
                    "6. Validate spacing/typography/contrast; fix a11y issues.",
                    "",
                ]
            )
            + "\n",
            encoding="utf-8",
        )

        return CloneBundleResult(output_dir=str(out_dir), session_dir=str(session_path))
