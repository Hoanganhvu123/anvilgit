"""Interface contract for AnvilGit `diff_analysis`."""

from __future__ import annotations

from typing import Protocol


class DiffAnalysisContract(Protocol):
    """Contract implemented by `diff_analysis` processors."""

    def handle(self, payload: dict[str, object]) -> dict[str, object]:
        """Process a domain payload and return normalized output."""
