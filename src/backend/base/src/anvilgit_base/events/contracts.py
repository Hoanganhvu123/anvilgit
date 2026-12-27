"""Interface contract for AnvilGit `events`."""

from __future__ import annotations

from typing import Protocol


class EventsContract(Protocol):
    """Contract implemented by `events` processors."""

    def handle(self, payload: dict[str, object]) -> dict[str, object]:
        """Process a domain payload and return normalized output."""
