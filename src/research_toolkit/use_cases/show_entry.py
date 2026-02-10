from __future__ import annotations

from dataclasses import dataclass

from research_toolkit.core.interfaces import LibraryRepository


@dataclass(frozen=True)
class ShowEntryRequest:
    entry_id: str


class ShowEntryUseCase:
    def __init__(self, repo: LibraryRepository) -> None:
        self._repo = repo

    def execute(self, request: ShowEntryRequest) -> dict:
        self._repo.ensure_initialized()
        return self._repo.get_entry(request.entry_id)
