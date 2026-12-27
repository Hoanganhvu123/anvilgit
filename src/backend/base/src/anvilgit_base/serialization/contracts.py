"""Interface contract for AnvilGit `serialization`."""

from __future__ import annotations

from typing import Protocol


class SerializationContract(Protocol):
    """Contract implemented by `serialization` processors."""

    def handle(self, payload: dict[str, object]) -> dict[str, object]:
        """Process a domain payload and return normalized output."""
