"""Interface contract for AnvilGit `code_search`."""

from __future__ import annotations

from typing import Protocol


class CodeSearchContract(Protocol):
    """Contract implemented by `code_search` processors."""

    def handle(self, payload: dict[str, object]) -> dict[str, object]:
        """Process a domain payload and return normalized output."""
