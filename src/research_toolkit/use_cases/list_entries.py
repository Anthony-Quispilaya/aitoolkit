from __future__ import annotations

from dataclasses import dataclass

from research_toolkit.core.interfaces import LibraryRepository


@dataclass(frozen=True)
class ListEntriesRequest:
    limit: int = 50


class ListEntriesUseCase:
    def __init__(self, repo: LibraryRepository) -> None:
        self._repo = repo

    def execute(self, request: ListEntriesRequest) -> list[dict]:
        self._repo.ensure_initialized()
        entries = self._repo.list_entries()
        return entries[: request.limit]
