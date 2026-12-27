"""Interface contract for AnvilGit `ci_dag`."""

from __future__ import annotations

from typing import Protocol


class CiDagContract(Protocol):
    """Contract implemented by `ci_dag` processors."""

    def handle(self, payload: dict[str, object]) -> dict[str, object]:
        """Process a domain payload and return normalized output."""
