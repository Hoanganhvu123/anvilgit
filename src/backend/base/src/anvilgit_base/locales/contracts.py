"""Interface contract for AnvilGit `locales`."""

from __future__ import annotations

from typing import Protocol


class LocalesContract(Protocol):
    """Contract implemented by `locales` processors."""

    def handle(self, payload: dict[str, object]) -> dict[str, object]:
        """Process a domain payload and return normalized output."""
