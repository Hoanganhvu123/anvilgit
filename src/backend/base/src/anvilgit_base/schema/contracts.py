"""Interface contract for AnvilGit `schema`."""

from __future__ import annotations

from typing import Protocol


class SchemaContract(Protocol):
    """Contract implemented by `schema` processors."""

    def handle(self, payload: dict[str, object]) -> dict[str, object]:
        """Process a domain payload and return normalized output."""
