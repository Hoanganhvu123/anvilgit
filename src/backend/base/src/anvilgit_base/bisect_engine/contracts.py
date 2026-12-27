"""Interface contract for AnvilGit `bisect_engine`."""

from __future__ import annotations

from typing import Protocol


class BisectEngineContract(Protocol):
    """Contract implemented by `bisect_engine` processors."""

    def handle(self, payload: dict[str, object]) -> dict[str, object]:
        """Process a domain payload and return normalized output."""
