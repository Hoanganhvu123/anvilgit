"""Interface contract for AnvilGit `agent_trails`."""

from __future__ import annotations

from typing import Protocol


class AgentTrailsContract(Protocol):
    """Contract implemented by `agent_trails` processors."""

    def handle(self, payload: dict[str, object]) -> dict[str, object]:
        """Process a domain payload and return normalized output."""
