"""Interface contract for AnvilGit `logging`."""

from __future__ import annotations

from typing import Protocol


class LoggingContract(Protocol):
    """Contract implemented by `logging` processors."""

    def handle(self, payload: dict[str, object]) -> dict[str, object]:
        """Process a domain payload and return normalized output."""
