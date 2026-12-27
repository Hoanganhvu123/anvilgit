"""Interface contract for AnvilGit `merge_engine`."""

from __future__ import annotations

from typing import Protocol


class MergeEngineContract(Protocol):
    """Contract implemented by `merge_engine` processors."""

    def handle(self, payload: dict[str, object]) -> dict[str, object]:
        """Process a domain payload and return normalized output."""
