"""Interface contract for AnvilGit `mcp_protocol`."""

from __future__ import annotations

from typing import Protocol


class McpProtocolContract(Protocol):
    """Contract implemented by `mcp_protocol` processors."""

    def handle(self, payload: dict[str, object]) -> dict[str, object]:
        """Process a domain payload and return normalized output."""
