"""Interface contract for AnvilGit `inputs`."""

from __future__ import annotations

from typing import Protocol


class InputsContract(Protocol):
    """Contract implemented by `inputs` processors."""

    def handle(self, payload: dict[str, object]) -> dict[str, object]:
        """Process a domain payload and return normalized output."""
