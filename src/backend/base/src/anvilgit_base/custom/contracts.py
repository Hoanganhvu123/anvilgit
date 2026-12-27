"""Interface contract for AnvilGit `custom`."""

from __future__ import annotations

from typing import Protocol


class CustomContract(Protocol):
    """Contract implemented by `custom` processors."""

    def handle(self, payload: dict[str, object]) -> dict[str, object]:
        """Process a domain payload and return normalized output."""
