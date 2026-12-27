"""Interface contract for AnvilGit `ai_evals`."""

from __future__ import annotations

from typing import Protocol


class AiEvalsContract(Protocol):
    """Contract implemented by `ai_evals` processors."""

    def handle(self, payload: dict[str, object]) -> dict[str, object]:
        """Process a domain payload and return normalized output."""
