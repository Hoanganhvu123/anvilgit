"""Interface contract for AnvilGit `mirror_sync`."""

from __future__ import annotations

from typing import Protocol


class MirrorSyncContract(Protocol):
    """Contract implemented by `mirror_sync` processors."""

    def handle(self, payload: dict[str, object]) -> dict[str, object]:
        """Process a domain payload and return normalized output."""
