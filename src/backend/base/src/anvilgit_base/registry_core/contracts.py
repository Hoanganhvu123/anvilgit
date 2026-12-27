"""Interface contract for AnvilGit `registry_core`."""

from __future__ import annotations

from typing import Protocol


class RegistryCoreContract(Protocol):
    """Contract implemented by `registry_core` processors."""

    def handle(self, payload: dict[str, object]) -> dict[str, object]:
        """Process a domain payload and return normalized output."""
