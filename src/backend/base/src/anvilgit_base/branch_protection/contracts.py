"""Interface contract for AnvilGit `branch_protection`."""

from __future__ import annotations

from typing import Protocol


class BranchProtectionContract(Protocol):
    """Contract implemented by `branch_protection` processors."""

    def handle(self, payload: dict[str, object]) -> dict[str, object]:
        """Process a domain payload and return normalized output."""
