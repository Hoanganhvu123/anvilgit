"""Interface contract for AnvilGit `field_typing`."""

from __future__ import annotations

from typing import Protocol


class FieldTypingContract(Protocol):
    """Contract implemented by `field_typing` processors."""

    def handle(self, payload: dict[str, object]) -> dict[str, object]:
        """Process a domain payload and return normalized output."""
