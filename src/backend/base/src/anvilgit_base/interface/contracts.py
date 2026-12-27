"""Interface contract for AnvilGit `interface`."""

from __future__ import annotations

from typing import Protocol


class InterfaceContract(Protocol):
    """Contract implemented by `interface` processors."""

    def handle(self, payload: dict[str, object]) -> dict[str, object]:
        """Process a domain payload and return normalized output."""
