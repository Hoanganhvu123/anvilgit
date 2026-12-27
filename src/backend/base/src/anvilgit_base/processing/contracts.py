"""Interface contract for AnvilGit `processing`."""

from __future__ import annotations

from typing import Protocol


class ProcessingContract(Protocol):
    """Contract implemented by `processing` processors."""

    def handle(self, payload: dict[str, object]) -> dict[str, object]:
        """Process a domain payload and return normalized output."""
