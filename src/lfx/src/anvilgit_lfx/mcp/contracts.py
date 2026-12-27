"""Contracts for `anvilgit_lfx.mcp`."""

from __future__ import annotations

from typing import Protocol


class McpProtocol(Protocol):
    """Protocol implemented by `mcp` runtime helpers."""

    def describe(self) -> dict[str, object]:
        """Return runtime metadata for diagnostics."""
