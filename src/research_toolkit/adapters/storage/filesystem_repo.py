from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from research_toolkit.core.entities import ResearchEntry
from research_toolkit.core.interfaces import LibraryRepository, PageContent
from research_toolkit.infra.redaction import redact_text


def _dt_to_iso(dt: datetime) -> str:
    return dt.replace(microsecond=0).isoformat() + "Z"


class FilesystemLibraryRepository(LibraryRepository):
    def __init__(self, *, base_dir: Path, workspace: str) -> None:
        self._base_dir = base_dir
        self._workspace = workspace

    @property
    def _ws_dir(self) -> Path:
        return self._base_dir / "workspaces" / self._workspace

    @property
    def _index_path(self) -> Path:
        return self._ws_dir / "index.json"

    def ensure_initialized(self) -> None:
        (self._ws_dir / "topics").mkdir(parents=True, exist_ok=True)
        (self._ws_dir / "cache").mkdir(parents=True, exist_ok=True)
        (self._ws_dir / "logs").mkdir(parents=True, exist_ok=True)

        if not self._index_path.exists():
            self._index_path.write_text(json.dumps({"entries": []}, indent=2), encoding="utf-8")

    def save_entry(self, entry: ResearchEntry, *, pages: list[PageContent], save_raw: bool) -> None:
        self.ensure_initialized()
        topic_dir = self._ws_dir / "topics" / entry.topic_slug
        entries_dir = topic_dir / "entries"
        entries_dir.mkdir(parents=True, exist_ok=True)

        timestamp = entry.created_at.replace(microsecond=0).strftime("%Y-%m-%dT%H%M%SZ")
        entry_dir = entries_dir / f"{timestamp}_{entry.id}"
        entry_dir.mkdir(parents=True, exist_ok=True)
        (entry_dir / "raw").mkdir(parents=True, exist_ok=True)

        # Write summary + plan (redacted)
        (entry_dir / "summary.md").write_text(redact_text(entry.summary_markdown), encoding="utf-8")
        if entry.plan_markdown:
            (entry_dir / "plan.md").write_text(redact_text(entry.plan_markdown), encoding="utf-8")

        # Write metadata
        metadata = {
            "id": entry.id,
            "topic_slug": entry.topic_slug,
            "query": entry.query,
            "created_at": _dt_to_iso(entry.created_at),
            "updated_at": _dt_to_iso(entry.updated_at),
            "tags": entry.tags,
            "entry_type": entry.entry_type,
            "extra": entry.extra,
        }
        (entry_dir / "metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")

        # Write notes (confidence)
        notes_payload = {"confidence_notes": redact_text(entry.confidence_notes)}
        (entry_dir / "notes.json").write_text(
            json.dumps(notes_payload, indent=2),
            encoding="utf-8",
        )

        # Write sources
        sources_payload = []
        for s in entry.citations:
            sources_payload.append(
                {
                    "url": s.url,
                    "title": redact_text(s.title or "") or None,
                    "snippet": redact_text(s.snippet or "") or None,
                    "provider": s.provider,
                    "quality_score": s.quality_score,
                    "retrieved_at": _dt_to_iso(s.retrieved_at) if s.retrieved_at else None,
                    "content_hash": s.content_hash,
                }
            )
        (entry_dir / "sources.json").write_text(
            json.dumps(sources_payload, indent=2),
            encoding="utf-8",
        )

        # Bounded raw captures (text + optional html)
        if save_raw:
            for i, page in enumerate(pages[:10], start=1):
                (entry_dir / "raw" / f"page_{i}.txt").write_text(
                    redact_text(page.text)[:200_000],
                    encoding="utf-8",
                )
                if page.raw_html:
                    (entry_dir / "raw" / f"page_{i}.html").write_text(
                        redact_text(page.raw_html)[:200_000],
                        encoding="utf-8",
                    )

        # Topic README
        readme = topic_dir / "README.md"
        if not readme.exists():
            readme.write_text(f"# {entry.topic_slug}\n\n", encoding="utf-8")

        # Update index
        index = json.loads(self._index_path.read_text(encoding="utf-8"))
        index_entry = {
            "id": entry.id,
            "topic_slug": entry.topic_slug,
            "query": entry.query,
            "created_at": _dt_to_iso(entry.created_at),
            "updated_at": _dt_to_iso(entry.updated_at),
            "path": str(entry_dir.relative_to(self._ws_dir)),
            "tags": entry.tags,
            "entry_type": entry.entry_type,
        }
        index["entries"].insert(0, index_entry)
        self._index_path.write_text(json.dumps(index, indent=2), encoding="utf-8")

    def list_entries(self) -> list[dict]:
        self.ensure_initialized()
        index = json.loads(self._index_path.read_text(encoding="utf-8"))
        return index.get("entries", [])

    def get_entry(self, entry_id: str) -> dict:
        self.ensure_initialized()
        index = json.loads(self._index_path.read_text(encoding="utf-8"))
        entries = index.get("entries", [])
        match = next((e for e in entries if e.get("id") == entry_id), None)
        if not match:
            raise KeyError(f"Entry not found: {entry_id}")

        entry_dir = self._ws_dir / match["path"]
        metadata = json.loads((entry_dir / "metadata.json").read_text(encoding="utf-8"))
        summary = (entry_dir / "summary.md").read_text(encoding="utf-8")
        notes = json.loads((entry_dir / "notes.json").read_text(encoding="utf-8"))
        sources = json.loads((entry_dir / "sources.json").read_text(encoding="utf-8"))
        plan_path = entry_dir / "plan.md"
        plan = plan_path.read_text(encoding="utf-8") if plan_path.exists() else None

        return {
            "metadata": metadata,
            "summary_markdown": summary,
            "confidence_notes": notes.get("confidence_notes"),
            "sources": sources,
            "plan_markdown": plan,
        }
