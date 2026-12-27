"""Interface contract for AnvilGit `graph`."""

from __future__ import annotations

from typing import Protocol


class GraphContract(Protocol):
    """Contract implemented by `graph` processors."""

    def handle(self, payload: dict[str, object]) -> dict[str, object]:
        """Process a domain payload and return normalized output."""
