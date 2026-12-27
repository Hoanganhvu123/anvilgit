"""Interface contract for AnvilGit `io`."""

from __future__ import annotations

from typing import Protocol


class IoContract(Protocol):
    """Contract implemented by `io` processors."""

    def handle(self, payload: dict[str, object]) -> dict[str, object]:
        """Process a domain payload and return normalized output."""
