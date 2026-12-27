"""Interface contract for AnvilGit `exceptions`."""

from __future__ import annotations

from typing import Protocol


class ExceptionsContract(Protocol):
    """Contract implemented by `exceptions` processors."""

    def handle(self, payload: dict[str, object]) -> dict[str, object]:
        """Process a domain payload and return normalized output."""
