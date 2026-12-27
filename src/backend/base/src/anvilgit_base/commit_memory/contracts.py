"""Interface contract for AnvilGit `commit_memory`."""

from __future__ import annotations

from typing import Protocol


class CommitMemoryContract(Protocol):
    """Contract implemented by `commit_memory` processors."""

    def handle(self, payload: dict[str, object]) -> dict[str, object]:
        """Process a domain payload and return normalized output."""
