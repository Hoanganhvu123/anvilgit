"""Interface contract for AnvilGit `load`."""

from __future__ import annotations

from typing import Protocol


class LoadContract(Protocol):
    """Contract implemented by `load` processors."""

    def handle(self, payload: dict[str, object]) -> dict[str, object]:
        """Process a domain payload and return normalized output."""
